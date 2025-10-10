import os
import sys
import csv
from datetime import datetime
from collections import defaultdict, deque
from threading import Thread, Lock
from typing import Dict, Deque, List

from flask import Flask, render_template, request, jsonify, send_from_directory


# Ensure project root on sys.path
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from FyresIntegration import automated_login, place_order, get_position  # noqa: E402
from FyresIntegration import read_credentials as _fy_read_credentials  # noqa: E402
from FyresIntegration import get_ltp as fy_get_ltp  # noqa: E402
from fyers_apiv3.FyersWebsocket import data_ws  # noqa: E402


app = Flask(__name__, template_folder=os.path.join(PROJECT_ROOT, 'templates'), static_folder=os.path.join(PROJECT_ROOT, 'static'))


class TickStore:
    def __init__(self) -> None:
        self.store: Dict[str, Deque[dict]] = defaultdict(lambda: deque(maxlen=10))
        self.lock = Lock()

    def add(self, symbol: str, payload: dict) -> None:
        with self.lock:
            self.store[symbol].appendleft(payload)

    def get(self, symbol: str) -> List[dict]:
        with self.lock:
            return list(self.store.get(symbol, deque()))

    def clear(self, symbol: str | None = None) -> None:
        with self.lock:
            if symbol:
                self.store[symbol].clear()
            else:
                self.store.clear()


tick_store = TickStore()
fyers_logged_in = False
ws_connected = False
ws_client = None
subscribed_symbols = set()
latest_symbols: List[str] = []
active_trades: Dict[str, dict] = {}
trades_lock = Lock()
alerts: Deque[str] = deque(maxlen=100)


def read_credentials() -> dict:
    """
    Delegate to FyresIntegration.read_credentials which resolves in this order:
      1) Provided path
      2) Next to EXE (when frozen)
      3) Current working directory
      4) Next to this source file
      5) Bundled (sys._MEIPASS)
    """
    return _fy_read_credentials(None)


def build_symbols_from_trade_settings() -> List[str]:
    symbols: List[str] = []
    path = os.path.join(PROJECT_ROOT, 'TradeSettings.csv')
    if not os.path.exists(path):
        return symbols
    with open(path, newline='') as f:
        for row in csv.DictReader(f):
            try:
                underlying = (row.get('Symbol') or '').strip()
                expiry = (row.get('EXPIERY') or '').strip()
                if not (underlying and expiry):
                    continue
                # Replicate main.py monthly FUT logic: YYMON + FUT
                dt = datetime.strptime(expiry, '%d-%m-%Y')
                new_date_string = dt.strftime('%y%b').upper()
                if underlying == 'SENSEX':
                    sym = f"BSE:{underlying}{new_date_string}FUT"
                else:
                    sym = f"NSE:{underlying}{new_date_string}FUT"
                symbols.append(sym)
            except Exception:
                continue
    global latest_symbols
    latest_symbols = symbols[:]
    return symbols


def start_fyers_ws() -> None:
    try:
        # Read credentials like main.py
        creds = read_credentials()
        print("Starting Fyers login...")
        
        # Login like main.py
        automated_login(
            client_id=creds.get('client_id'),
            redirect_uri=creds.get('redirect_uri'),
            secret_key=creds.get('secret_key'),
            FY_ID=creds.get('FY_ID'),
            PIN=creds.get('PIN'),
            TOTP_KEY=creds.get('totpkey')
        )
        global fyers_logged_in
        fyers_logged_in = True
        print("Fyers login completed")

        # Get symbols from TradeSettings like main.py
        syms = build_symbols_from_trade_settings()
        print(f"Built {len(syms)} symbols: {syms}")

        def on_message(message: dict):
            try:
                # Print full raw message for debugging as requested
                # print("WS RAW:", message)
                sym = message.get('symbol')
                if not sym:
                    return
                # Merge full tick like FyresIntegration (litemode=False provides rich fields)
                v = message.get('v', {}) or {}
                payload = {
                    'symbol': sym,
                    'ts': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    # Common fields
                    'type': message.get('type') or message.get('t'),
                    'ltp': message.get('ltp') or v.get('lp') or message.get('last_price'),
                    'prev_close_price': v.get('c'),
                    'high_price': v.get('h'),
                    'low_price': v.get('l'),
                    'open_price': v.get('o'),
                    'ch': v.get('ch'),
                    'chp': v.get('chp'),
                    'vol_traded_today': message.get('vol_traded_today') or v.get('volume') or v.get('v'),
                    'last_traded_time': message.get('last_traded_time') or v.get('tt') or v.get('exch_time') or v.get('et') or v.get('t'),
                    'bid_size': message.get('bid_size') or v.get('bidqty') or v.get('bq'),
                    'ask_size': message.get('ask_size') or v.get('askqty') or v.get('aq'),
                    'ask_price': message.get('ask_price') or v.get('ask') or v.get('sp'),
                    'bid_price': message.get('bid_price') or v.get('bid') or v.get('bp'),
                    'last_traded_qty': message.get('last_traded_qty') or v.get('ltq'),
                    'tot_buy_qty': message.get('tot_buy_qty') or v.get('tbq'),
                    'tot_sell_qty': message.get('tot_sell_qty') or v.get('tsq'),
                    'avg_trade_price': message.get('avg_trade_price') or v.get('ap'),
                }
                # Also copy any remaining keys under 'v'
                for k, val in v.items():
                    if k not in payload:
                        payload[k] = val
                tick_store.add(sym, payload)
                # print(f"Received tick: {sym} = {payload.get('ltp')}")
            except Exception as e:
                print(f"Error processing message: {e}")

        def on_open():
            print("WebSocket connected, subscribing to symbols...")
            try:
                ws.subscribe(symbols=syms, data_type='SymbolUpdate')
                subscribed_symbols.update(syms)
            except Exception as e:
                print("Subscribe error:", e)
            ws.keep_running()

        def on_error(message):
            print(f"WebSocket error: {message}")

        def on_close(message):
            print(f"WebSocket closed: {message}")

        from FyresIntegration import access_token as fy_token
        print(f"Using access token: {fy_token[:20]}...")
        
        global ws_client
        ws = data_ws.FyersDataSocket(
            access_token=fy_token,
            log_path='',
            litemode=False,
            write_to_file=False,
            reconnect=True,
            on_connect=on_open,
            on_close=on_close,
            on_error=on_error,
            on_message=on_message
        )
        ws_client = ws
        global ws_connected
        ws_connected = True
        print("Starting WebSocket connection...")
        ws.connect()
        
    except Exception as e:
        print(f"Error in start_fyers_ws: {e}")
        import traceback
        traceback.print_exc()


def write_order_log(text: str) -> None:
    try:
        # When frozen by PyInstaller, write logs next to the executable
        if getattr(sys, 'frozen', False):
            base_dir = os.path.dirname(sys.executable)
        else:
            base_dir = PROJECT_ROOT

        path = os.path.join(base_dir, 'OrderLog.txt')
        with open(path, 'a', encoding='utf-8') as f:
            f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | {text}\n")
    except Exception as e:
        print('OrderLog write failed:', e)


def build_option_symbol(segment: str, symbol: str, expiry: str, option_type: str, strike: str, expiry_type: str) -> str:
    symbol = (symbol or '').upper().strip()
    option_type = (option_type or '').upper().strip()
    segment = (segment or 'NSE').upper().strip()
    expiry_type = (expiry_type or 'MONTHLY').upper().strip()

    # Normalize expiry: accept input type='date' (YYYY-MM-DD) or DD-MM-YYYY
    dt = None
    for fmt in ('%Y-%m-%d', '%d-%m-%Y'):
        try:
            dt = datetime.strptime(expiry, fmt)
            break
        except Exception:
            continue
    if not dt:
        raise ValueError('Invalid expiry date')

    if expiry_type == 'MONTHLY':
        new_date_string = dt.strftime('%y%b').upper()
        if segment == 'BSE' or symbol == 'SENSEX':
            return f"BSE:{symbol}{new_date_string}{strike}{option_type}"
        return f"NSE:{symbol}{new_date_string}{strike}{option_type}"
    else:
        # WEEKLY → YY + MonthLetter + DD (e.g., 25O14 for Oct 14, 2025)
        year_yy = dt.strftime('%y')
        month_letter = dt.strftime('%b').upper()[0]  # OCT -> O, NOV -> N, DEC -> D
        day_dd = dt.strftime('%d')
        expiry_formatted = f"{year_yy}{month_letter}{day_dd}"
        if segment == 'BSE' or symbol == 'SENSEX':
            # As per user's note keep monthly pattern var for SENSEX weekly
            new_date_string = dt.strftime('%y%b').upper()
            return f"BSE:{symbol}{new_date_string}{strike}{option_type}"
        return f"NSE:{symbol}{expiry_formatted}{strike}{option_type}"


def compute_levels(side: str, entry: float, sl_val: float, tp_val: float, calc_type: str) -> tuple[float, float]:
    side = side.upper()
    calc_type = calc_type.upper()
    if calc_type == 'INR':
        # For INR, we return the INR amounts directly (not price levels)
        # The monitoring will check unrealized P&L instead of price levels
        return float(sl_val), float(tp_val)
    elif calc_type == 'PERCENTAGE':
        sl_delta = entry * (float(sl_val) / 100.0)
        tp_delta = entry * (float(tp_val) / 100.0)
    elif calc_type == 'POINTS':
        sl_delta = float(sl_val)
        tp_delta = float(tp_val)
    else:
        # Default to POINTS
        sl_delta = float(sl_val)
        tp_delta = float(tp_val)

    if side == 'BUY':
        stoploss = entry - sl_delta
        target = entry + tp_delta
    else:
        stoploss = entry + sl_delta
        target = entry - tp_delta
    return stoploss, target


def latest_ltp_for(symbol: str) -> float | None:
    # Prefer in-memory tick first
    items = tick_store.get(symbol)
    if items:
        return items[0].get('ltp')
    try:
        return fy_get_ltp(symbol)
    except Exception as e:
        print('get_ltp failed:', e)
        return None


def monitor_trades() -> None:
    while True:
        try:
            with trades_lock:
                keys = list(active_trades.keys())
            for key in keys:
                with trades_lock:
                    trade = active_trades.get(key)
                if not trade:
                    continue
                
                ltp = latest_ltp_for(trade['fyers_symbol'])
                if ltp is None:
                    continue
                
                side = trade['side']
                calc_type = trade.get('calc_type', 'POINTS')
                
                trigger = None
                
                # Handle INR calculation type differently
                if calc_type == 'INR':
                    # For INR, we need to check unrealized P&L from position data
                    try:
                        positions_response = get_position()
                        if positions_response and 'netPositions' in positions_response:
                            for pos in positions_response['netPositions']:
                                if pos.get('symbol') == trade['fyers_symbol']:
                                    unrealized_pnl = float(pos.get('unrealized_profit', 0))
                                    sl_inr = float(trade['stoploss'])  # Negative value for stoploss
                                    tp_inr = float(trade['target'])   # Positive value for target
                                    
                                    print(f"Monitor INR | {key} | {trade['fyers_symbol']} | Unrealized P&L={unrealized_pnl:.2f} | SL={sl_inr} | TP={tp_inr}")
                                    
                                    if unrealized_pnl <= sl_inr:
                                        trigger = 'STOPLOSS'
                                    elif unrealized_pnl >= tp_inr:
                                        trigger = 'TARGET'
                                    break
                    except Exception as e:
                        print(f"Error fetching position data for INR monitoring: {e}")
                        continue
                else:
                    # Handle POINTS and PERCENTAGE calculation types (existing logic)
                    print(f"Monitor | {key} | {trade['fyers_symbol']} | side={side} | LTP={ltp} | SL={trade['stoploss']} | TP={trade['target']}")
                    
                    if side == 'BUY':
                        if ltp <= trade['stoploss']:
                            trigger = 'STOPLOSS'
                        elif ltp >= trade['target']:
                            trigger = 'TARGET'
                    else:
                        if ltp >= trade['stoploss']:
                            trigger = 'STOPLOSS'
                        elif ltp <= trade['target']:
                            trigger = 'TARGET'
                
                if trigger:
                    print(f"Monitor TRIGGER | {key} | {trade['fyers_symbol']} | {trigger} | LTP={ltp}")
                    # Send market exit in opposite direction
                    try:
                        exit_side_int = -1 if side == 'BUY' else 1
                        place_order(symbol=trade['fyers_symbol'], quantity=trade['quantity'], type=1, side=exit_side_int, price=float(ltp))
                    except Exception as ee:
                        print('Exit order failed:', ee)
                    msg = f"{key} {side} exit {trigger} at {ltp} for {trade['fyers_symbol']} (SL {trade['stoploss']}, TP {trade['target']})"
                    write_order_log(msg)
                    alerts.append(msg)
                    with trades_lock:
                        active_trades.pop(key, None)
        except Exception as e:
            print('monitor_trades error:', e)
        finally:
            import time
            time.sleep(1)


# Start background thread immediately when server launches
_bg_started = True
Thread(target=start_fyers_ws, daemon=True).start()
Thread(target=monitor_trades, daemon=True).start()


@app.route('/')
def index():
    return render_template('index.html', symbols=['NIFTY', 'BANKNIFTY', 'SENSEX'])


@app.get('/ticks')
def get_ticks():
    symbol = request.args.get('symbol', 'NIFTY').upper().strip()
    # Map UI names to actual symbols if needed
    mapping = {}
    # Prefer latest_symbols for actual subscribed instruments
    # If user passed a UI name like NIFTY, return its first matching latest symbol
    if symbol in ('NIFTY','BANKNIFTY','SENSEX'):
        for s in latest_symbols:
            if symbol=='NIFTY' and s.startswith('NSE:NIFTY'):
                return jsonify(tick_store.get(s))
            if symbol=='BANKNIFTY' and (s.startswith('NSE:BANKNIFTY') or s.startswith('NSE:NIFTYBANK')):
                return jsonify(tick_store.get(s))
            if symbol=='SENSEX' and s.startswith('BSE:SENSEX'):
                return jsonify(tick_store.get(s))
    return jsonify(tick_store.get(symbol))


@app.post('/start_scanner')
def start_scanner():
    symbol = request.form.get('symbol', '').upper().strip()
    # Map UI symbol to Fyers quote symbol
    index_map = {
        'NIFTY': 'NSE:NIFTY50-INDEX',
        'BANKNIFTY': 'NSE:NIFTYBANK-INDEX',
        'SENSEX': 'BSE:SENSEX-INDEX',
    }
    # Prefer matching one of the latest subscribed FUT symbols
    fy_sym = None
    if symbol in ('NIFTY','BANKNIFTY','SENSEX'):
        for s in latest_symbols:
            if symbol=='NIFTY' and s.startswith('NSE:NIFTY'):
                fy_sym = s; break
            if symbol=='BANKNIFTY' and (s.startswith('NSE:BANKNIFTY') or s.startswith('NSE:NIFTYBANK')):
                fy_sym = s; break
            if symbol=='SENSEX' and s.startswith('BSE:SENSEX'):
                fy_sym = s; break
    if not fy_sym:
        fy_sym = index_map.get(symbol, symbol)
    if fy_sym:
        tick_store.clear(fy_sym)
        # Subscribe on-the-fly if ws is alive and not already
        try:
            if ws_client and ws_connected and fy_sym not in subscribed_symbols:
                print(f"Subscribing on demand: {fy_sym}")
                ws_client.subscribe(symbols=[fy_sym], data_type='SymbolUpdate')
                subscribed_symbols.add(fy_sym)
        except Exception as e:
            print("On-demand subscribe error:", e)
    return jsonify({'ok': True, 'symbol': fy_sym})


@app.get('/status')
def status():
    return jsonify({
        'fyers_logged_in': fyers_logged_in,
        'ws_connected': ws_connected
    })


@app.post('/order')
def place_order_endpoint():
    try:
        side = request.form.get('side', 'BUY').upper()
        segment = request.form.get('segment', 'NSE').upper()
        symbol = request.form.get('symbol', '').upper().strip()
        expiry = request.form.get('expiry', '')
        option_type = request.form.get('option_type', 'CE').upper()
        strike = request.form.get('strike', '').strip()
        sl_val = request.form.get('stoploss_val', '0')
        tp_val = request.form.get('target_val', '0')
        calc_type = request.form.get('calc_type', 'POINTS').upper()
        expiry_type = request.form.get('expiry_type', 'MONTHLY').upper()
        lot_size = int(float(request.form.get('lot_size', '1')))

        fy_sym = build_option_symbol(segment, symbol, expiry, option_type, strike, expiry_type)
        ltp = latest_ltp_for(fy_sym)
        if ltp is None:
            return (f"Unable to fetch LTP for {fy_sym}", 400)
        stoploss, target = compute_levels(side, float(ltp), float(sl_val), float(tp_val), calc_type)

        side_int = 1 if side == 'BUY' else -1
        # Place entry as MARKET (type=1) at current LTP
        try:
            place_order(symbol=fy_sym, quantity=lot_size, type=1, side=side_int, price=float(ltp))
        except Exception as e:
            write_order_log(f"Order place failed {side} {fy_sym}: {e}")
            return (f"Order failed: {e}", 500)

        trade_id = f"Trade{int(datetime.now().timestamp())}"
        # Keep a snapshot of order data as per requested structure (for logs/inspection only)
        order_data = {
            'symbol': fy_sym,
            'qty': lot_size,
            'type': 1,
            'side': side_int,
            'productType': 'INTRADAY',
            'limitPrice': float(ltp),
            'stopPrice': 0,
            'validity': 'DAY',
            'disclosedQty': 0,
            'offlineOrder': False,
            'stopLoss': 0,
            'takeProfit': 0,
            'orderTag': 'entry'
        }
        with trades_lock:
            active_trades[trade_id] = {
                'side': side,
                'entry_price': float(ltp),
                'stoploss': stoploss,
                'target': target,
                'fyers_symbol': fy_sym,
                'quantity': lot_size,
                'calc_type': calc_type,
                'order': order_data,
            }
        write_order_log(f"{trade_id} {side} entry at {ltp} {fy_sym} SL {stoploss} TP {target} ({calc_type})")
        alerts.append(f"{side} placed for {fy_sym} at {ltp}. SL {stoploss}, TP {target}")
        return jsonify({'ok': True, 'trade_id': trade_id, 'symbol': fy_sym, 'entry': ltp, 'sl': stoploss, 'tp': target})
    except Exception as e:
        return (f"Error: {e}", 500)


@app.get('/alerts')
def get_alerts():
    out = []
    while alerts:
        out.append(alerts.popleft())
    return jsonify(out)


@app.get('/positions')
def get_positions():
    """Fetch current net positions from Fyers API"""
    try:
        if not fyers_logged_in:
            print("POSITIONS ERROR: Not logged in to Fyers")
            return jsonify({'error': 'Not logged in to Fyers'}), 401
        
        print("FETCHING POSITIONS...")
        positions_response = get_position()
        # print("=" * 50)
        # # print("POSITIONS RESPONSE:")
        # # print(f"Type: {type(positions_response)}")
        print(f"Content: {positions_response}")
        # print("=" * 50)
        
        return jsonify({
            'success': True,
            'positions': positions_response,
            'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        })
    except Exception as e:
        print(f"POSITIONS ERROR: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@app.post('/exit_position')
def exit_position():
    """Exit a single position by placing opposite order"""
    try:
        if not fyers_logged_in:
            return jsonify({'error': 'Not logged in to Fyers'}), 401
        
        symbol = request.form.get('symbol', '').strip()
        quantity = int(float(request.form.get('quantity', '0')))
        side = request.form.get('side', '').upper()
        
        if not symbol or quantity <= 0 or side not in ['BUY', 'SELL']:
            return jsonify({'error': 'Invalid parameters'}), 400
        
        # Get current LTP
        ltp = latest_ltp_for(symbol)
        if ltp is None:
            print(f"LTP not available for {symbol}, trying to fetch from API...")
            try:
                from FyresIntegration import get_ltp
                ltp = get_ltp(symbol)
                if ltp is None:
                    return jsonify({'error': f'Unable to fetch LTP for {symbol}. Symbol may not be subscribed or market closed.'}), 400
            except Exception as e:
                print(f"API LTP fetch failed for {symbol}: {e}")
                return jsonify({'error': f'Unable to fetch LTP for {symbol}: {e}'}), 400
        
        # Place opposite order
        side_int = 1 if side == 'BUY' else -1
        try:
            place_order(symbol=symbol, quantity=quantity, type=1, side=side_int, price=float(ltp))
        except Exception as e:
            write_order_log(f"Exit order failed {side} {symbol}: {e}")
            return jsonify({'error': f'Order failed: {e}'}), 500
        
        # Remove from active trades tracking
        with trades_lock:
            trades_to_remove = []
            for trade_id, trade in active_trades.items():
                if trade['fyers_symbol'] == symbol:
                    trades_to_remove.append(trade_id)
            
            for trade_id in trades_to_remove:
                del active_trades[trade_id]
                print(f"Removed trade tracking for {trade_id} - position closed via Net Position tab")
        
        write_order_log(f"Position closed: {symbol} {side} {quantity} @ {ltp}")
        alerts.append(f"Position closed: {symbol} {side} {quantity}")
        
        return jsonify({'success': True, 'message': f'Position closed: {symbol} {side} {quantity}'})
        
    except Exception as e:
        print(f"Exit position error: {e}")
        return jsonify({'error': str(e)}), 500


@app.post('/square_up_all')
def square_up_all():
    """Square up all positions by closing them"""
    try:
        if not fyers_logged_in:
            return jsonify({'error': 'Not logged in to Fyers'}), 401
        
        # Get current positions
        positions_response = get_position()
        if not positions_response or 'netPositions' not in positions_response:
            return jsonify({'error': 'Unable to fetch positions'}), 400
        
        closed_count = 0
        errors = []
        
        for pos in positions_response['netPositions']:
            symbol = pos.get('symbol', '')
            net_qty = pos.get('netQty', 0)
            side = pos.get('side', 0)
            
            if not symbol or net_qty == 0:
                continue
            
            # Determine exit side
            exit_side = 'SELL' if side == 1 else 'BUY'
            
            try:
                # Get current LTP
                ltp = latest_ltp_for(symbol)
                if ltp is None:
                    print(f"LTP not available for {symbol}, trying to fetch from API...")
                    try:
                        from FyresIntegration import get_ltp
                        ltp = get_ltp(symbol)
                        if ltp is None:
                            errors.append(f"No LTP available for {symbol}")
                            continue
                    except Exception as e:
                        errors.append(f"LTP fetch failed for {symbol}: {e}")
                        continue
                
                # Place exit order
                side_int = 1 if exit_side == 'BUY' else -1
                place_order(symbol=symbol, quantity=net_qty, type=1, side=side_int, price=float(ltp))
                
                write_order_log(f"Square up: {symbol} {exit_side} {net_qty} @ {ltp}")
                closed_count += 1
                
            except Exception as e:
                error_msg = f"Failed to close {symbol}: {e}"
                errors.append(error_msg)
                write_order_log(error_msg)
        
        # Clear all active trades tracking
        with trades_lock:
            active_trades.clear()
            print("Cleared all trade tracking - positions squared up")
        
        if closed_count > 0:
            alerts.append(f"Squared up {closed_count} positions")
        
        return jsonify({
            'success': True, 
            'closed_count': closed_count,
            'errors': errors,
            'message': f'Squared up {closed_count} positions'
        })
        
    except Exception as e:
        print(f"Square up all error: {e}")
        return jsonify({'error': str(e)}), 500


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=8000, debug=False)


