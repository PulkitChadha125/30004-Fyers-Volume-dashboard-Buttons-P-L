import os
import sys
import csv
import json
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

# TrueData integration
try:
    from truedata import TD_live
    TRUEDATA_AVAILABLE = True
except ImportError:
    print("TrueData not available. Install with: pip install truedata")
    TRUEDATA_AVAILABLE = False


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


class ZoneStore:
    def __init__(self) -> None:
        # Zone 1 & 2: 20 records each, Zone 3,4,5: 15 records each
        self.zones = {
            'zone1': deque(maxlen=20),
            'zone2': deque(maxlen=20), 
            'zone3': deque(maxlen=15),
            'zone4': deque(maxlen=15),
            'zone5': deque(maxlen=15)
        }
        self.lock = Lock()
        self.persistence_file = os.path.join(PROJECT_ROOT, 'zone_data.json')
        self.load_from_file()

    def add_to_zone(self, zone: str, record: dict) -> None:
        with self.lock:
            if zone in self.zones:
                self.zones[zone].appendleft(record)  # Latest first
                self.save_to_file()

    def get_zone_data(self, zone: str) -> List[dict]:
        with self.lock:
            return list(self.zones.get(zone, deque()))

    def clear_zone(self, zone: str) -> None:
        with self.lock:
            if zone in self.zones:
                self.zones[zone].clear()
                self.save_to_file()

    def save_to_file(self) -> None:
        try:
            data = {}
            for zone, records in self.zones.items():
                data[zone] = list(records)
            
            with open(self.persistence_file, 'w') as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            print(f"Error saving zone data: {e}")

    def load_from_file(self) -> None:
        try:
            if os.path.exists(self.persistence_file):
                with open(self.persistence_file, 'r') as f:
                    data = json.load(f)
                
                for zone, records in data.items():
                    if zone in self.zones:
                        self.zones[zone].extend(records)
        except Exception as e:
            print(f"Error loading zone data: {e}")


tick_store = TickStore()
zone_store = ZoneStore()
fyers_logged_in = False
truedata_connected = False
truedata_client = None
latest_symbols: List[str] = []
active_trades: Dict[str, dict] = {}
trades_lock = Lock()
alerts: Deque[str] = deque(maxlen=100)

# TrueData configuration
TD_USER = None
TD_PASSWORD = None
TD_SYMBOLS = ["NIFTY-I", "BANKNIFTY-I", "SENSEX-I"]
TD_PORT = 8084
TD_HOST = "push.truedata.in"

# Zone thresholds (default values)
zone_thresholds = {
    'zone1': (75.0, 150.0),
    'zone2': (150.0, 300.0),
    'zone3': (300.0, 500.0),
    'zone4': (500.0, 700.0),
    'zone5': (700.0, float('inf'))
}

# Currently selected symbol for filtering
selected_symbol = 'NIFTY'  # Default to NIFTY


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


def read_truedata_credentials() -> dict:
    """Read TrueData credentials from CSV file"""
    try:
        csv_path = os.path.join(PROJECT_ROOT, 'TrueDataCredentials.csv')
        if not os.path.exists(csv_path):
            print("TrueDataCredentials.csv not found, using environment variables")
            return {
                'username': os.getenv('TRUEDATA_USER', ''),
                'password': os.getenv('TRUEDATA_PASSWORD', '')
            }
        
        with open(csv_path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            row = next(reader, {})
            return {
                'username': row.get('username', ''),
                'password': row.get('password', '')
            }
    except Exception as e:
        print(f"Error reading TrueData credentials: {e}")
        return {'username': '', 'password': ''}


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


def start_fyers_login() -> None:
    """Start Fyers login for trading operations"""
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

    except Exception as e:
        print(f"Error in Fyers login: {e}")
        import traceback
        traceback.print_exc()


def start_truedata_feed() -> None:
    """Start TrueData feed for dashboard display"""
    if not TRUEDATA_AVAILABLE:
        print("TrueData not available. Dashboard will show no data.")
        return
        
    try:
        print(f"Starting TrueData connection...")
        print(f"Symbols: {TD_SYMBOLS}")
        
        # Load TrueData credentials
        global TD_USER, TD_PASSWORD
        td_creds = read_truedata_credentials()
        TD_USER = td_creds['username']
        TD_PASSWORD = td_creds['password']
        
        if not TD_USER or not TD_PASSWORD:
            print("TrueData credentials not found in CSV or environment variables")
            return
        
        print(f"Using TrueData credentials: {TD_USER}")
        
        # Create TrueData client
        global truedata_client
        truedata_client = TD_live(
            TD_USER,
            TD_PASSWORD,
            live_port=TD_PORT,
            url=TD_HOST,
            log_level=20,  # INFO level
            log_format="%(message)s",
        )

        @truedata_client.trade_callback
        def on_trade(tick):
            try:
                # Extract data from TrueData tick
                symbol = getattr(tick, 'symbol', None) or getattr(tick, 'sym', None)
                ltp = getattr(tick, 'ltp', None) or getattr(tick, 'last_price', None) or getattr(tick, 'price', None)
                ltq = getattr(tick, 'ltq', None) or getattr(tick, 'last_qty', None) or getattr(tick, 'qty', None) or getattr(tick, 'quantity', None)
                ts = getattr(tick, 'timestamp', None) or getattr(tick, 'ts', None) or getattr(tick, 'time', None)
                
                if not symbol or ltp is None:
                    return
                
                # Create payload for dashboard
                payload = {
                    'symbol': symbol,
                    'ltp': float(ltp) if ltp is not None else None,
                    'last_traded_qty': int(ltq) if ltq is not None else 0,
                    'ts': ts.strftime('%Y-%m-%d %H:%M:%S') if hasattr(ts, 'strftime') else str(ts) if ts else datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                }
                
                # Store in tick store for dashboard
                tick_store.add(symbol, payload)
                
                # Classify into zones based on LTQ and selected symbol
                global selected_symbol
                classify_into_zones(payload, selected_symbol)
                
                # Tick data processed silently
                
            except Exception as e:
                print(f"Error processing TrueData tick: {e}")

        @truedata_client.bidask_callback
        def on_bidask(ba):
            try:
                symbol = getattr(ba, 'symbol', None) or getattr(ba, 'sym', None)
                bid_px = getattr(ba, 'best_bid_price', None) or getattr(ba, 'bid_price', None) or getattr(ba, 'best_bid', None) or getattr(ba, 'bid', None)
                ask_px = getattr(ba, 'best_ask_price', None) or getattr(ba, 'ask_price', None) or getattr(ba, 'best_ask', None) or getattr(ba, 'ask', None)
                ts = getattr(ba, 'timestamp', None) or getattr(ba, 'ts', None) or getattr(ba, 'time', None)
                
                if symbol:
                    print(f"[BIDASK] {symbol} bid={bid_px} ask={ask_px} ts={ts}")
            except Exception as e:
                print(f"Error processing TrueData bidask: {e}")

        # Start live data
        truedata_client.start_live_data(TD_SYMBOLS)
        global truedata_connected
        truedata_connected = True
        print("TrueData connection started")
        
    except Exception as e:
        print(f"Error in TrueData connection: {e}")
        import traceback
        traceback.print_exc()


def classify_into_zones(tick_data: dict, selected_symbol: str = None) -> None:
    """Classify tick data into zones based on LTQ value and selected symbol"""
    try:
        ltq = tick_data.get('last_traded_qty', 0)
        symbol = tick_data.get('symbol', '')
        
        if not isinstance(ltq, (int, float)) or ltq <= 0:
            return
        
        # Filter by selected symbol if specified
        if selected_symbol:
            symbol_mapping = {
                'NIFTY': 'NIFTY-I',
                'BANKNIFTY': 'BANKNIFTY-I', 
                'SENSEX': 'SENSEX-I'
            }
            expected_symbol = symbol_mapping.get(selected_symbol)
            if expected_symbol and symbol != expected_symbol:
                return  # Skip this record if it doesn't match selected symbol
            
        # Use global zone thresholds
        global zone_thresholds
        
        # Find appropriate zone
        for zone, (low, high) in zone_thresholds.items():
            if low <= ltq < high:
                zone_store.add_to_zone(zone, tick_data)
                print(f"Added to {zone}: {symbol} LTQ={ltq}")
                break
                
    except Exception as e:
        print(f"Error classifying into zones: {e}")
        import traceback
        traceback.print_exc()


@app.post('/update_zone_thresholds')
def update_zone_thresholds():
    """Update zone thresholds from UI and clear all existing zones"""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'No data provided'}), 400
            
        # Store thresholds globally for zone classification - convert to float
        global zone_thresholds
        zone_thresholds = {
            'zone1': (float(data.get('zone1_low', 75)), float(data.get('zone1_high', 150))),
            'zone2': (float(data.get('zone2_low', 150)), float(data.get('zone2_high', 300))),
            'zone3': (float(data.get('zone3_low', 300)), float(data.get('zone3_high', 500))),
            'zone4': (float(data.get('zone4_low', 500)), float(data.get('zone4_high', 700))),
            'zone5': (float(data.get('zone5_low', 700)), float('inf'))
        }
        
        # Clear all existing zones when thresholds are updated
        for zone in ['zone1', 'zone2', 'zone3', 'zone4', 'zone5']:
            zone_store.clear_zone(zone)
        
        print(f"Zone thresholds updated and all zones cleared: {zone_thresholds}")
        
        return jsonify({
            'success': True, 
            'message': 'Zone thresholds updated and all zones cleared',
            'thresholds': zone_thresholds
        })
        
    except Exception as e:
        print(f"Error updating zone thresholds: {e}")
        return jsonify({'error': str(e)}), 500


@app.post('/update_selected_symbol')
def update_selected_symbol():
    """Update selected symbol and clear all zones"""
    try:
        data = request.get_json()
        if not data or 'symbol' not in data:
            return jsonify({'error': 'Symbol not provided'}), 400
            
        global selected_symbol
        selected_symbol = data['symbol']
        
        # Clear all existing zones when symbol changes
        for zone in ['zone1', 'zone2', 'zone3', 'zone4', 'zone5']:
            zone_store.clear_zone(zone)
        
        print(f"Selected symbol updated to: {selected_symbol}, all zones cleared")
        
        return jsonify({
            'success': True, 
            'message': f'Selected symbol updated to {selected_symbol}, all zones cleared',
            'symbol': selected_symbol
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500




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
    # For TrueData symbols, get from tick store
    if symbol in TD_SYMBOLS:
        items = tick_store.get(symbol)
        if items:
            return items[0].get('ltp')
        return None
    
    # For Fyers symbols (options/futures), use API
    try:
        return fy_get_ltp(symbol)
    except Exception as e:
        print(f'get_ltp failed for {symbol}: {e}')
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


# Start background threads immediately when server launches
_bg_started = True
Thread(target=start_fyers_login, daemon=True).start()
Thread(target=start_truedata_feed, daemon=True).start()
Thread(target=monitor_trades, daemon=True).start()


@app.route('/')
def index():
    return render_template('index_server2.html', symbols=['NIFTY', 'BANKNIFTY', 'SENSEX'])


@app.get('/ticks')
def get_ticks():
    symbol = request.args.get('symbol', 'NIFTY').upper().strip()
    
    # Map UI names to TrueData symbols
    symbol_mapping = {
        'NIFTY': 'NIFTY-I',
        'BANKNIFTY': 'BANKNIFTY-I', 
        'SENSEX': 'SENSEX-I'
    }
    
    truedata_symbol = symbol_mapping.get(symbol, symbol)
    return jsonify(tick_store.get(truedata_symbol))


@app.get('/zones')
def get_zones():
    """Get all zone data"""
    return jsonify({
        'zone1': zone_store.get_zone_data('zone1'),
        'zone2': zone_store.get_zone_data('zone2'),
        'zone3': zone_store.get_zone_data('zone3'),
        'zone4': zone_store.get_zone_data('zone4'),
        'zone5': zone_store.get_zone_data('zone5')
    })


@app.get('/zone/<zone_name>')
def get_zone(zone_name: str):
    """Get specific zone data"""
    if zone_name not in ['zone1', 'zone2', 'zone3', 'zone4', 'zone5']:
        return jsonify({'error': 'Invalid zone name'}), 400
    
    return jsonify(zone_store.get_zone_data(zone_name))


@app.post('/zone/<zone_name>/clear')
def clear_zone(zone_name: str):
    """Clear specific zone data"""
    if zone_name not in ['zone1', 'zone2', 'zone3', 'zone4', 'zone5']:
        return jsonify({'error': 'Invalid zone name'}), 400
    
    zone_store.clear_zone(zone_name)
    return jsonify({'success': True, 'message': f'{zone_name} cleared'})


@app.post('/start_scanner')
def start_scanner():
    """Start scanner - now just clears zones for fresh start"""
    symbol = request.form.get('symbol', '').upper().strip()
    
    # Clear all zones for fresh start
    for zone in ['zone1', 'zone2', 'zone3', 'zone4', 'zone5']:
        zone_store.clear_zone(zone)
    
    return jsonify({'ok': True, 'symbol': symbol, 'message': 'Scanner started - zones cleared'})


@app.get('/status')
def status():
    return jsonify({
        'fyers_logged_in': fyers_logged_in,
        'truedata_connected': truedata_connected,
        'truedata_available': TRUEDATA_AVAILABLE
    })


@app.post('/order')
def place_order_endpoint():
    try:
        print(f"[ORDER DEBUG] Form data: {dict(request.form)}")
        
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

        print(f"[ORDER DEBUG] Parsed: side={side}, symbol={symbol}, expiry={expiry}, strike={strike}, sl_val={sl_val}, tp_val={tp_val}")

        fy_sym = build_option_symbol(segment, symbol, expiry, option_type, strike, expiry_type)
        print(f"[ORDER DEBUG] Built symbol: {fy_sym}")
        
        ltp = latest_ltp_for(fy_sym)
        print(f"[ORDER DEBUG] LTP: {ltp}")
        
        if ltp is None:
            print(f"[ORDER DEBUG] LTP is None for {fy_sym}")
            return (f"Unable to fetch LTP for {fy_sym}", 400)
        stoploss, target = compute_levels(side, float(ltp), float(sl_val), float(tp_val), calc_type)
        print(f"[ORDER DEBUG] Computed levels: SL={stoploss}, TP={target}")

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


