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

from FyresIntegration import automated_login  # noqa: E402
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


def read_credentials() -> dict:
    creds = {}
    path = os.path.join(PROJECT_ROOT, 'FyersCredentials.csv')
    with open(path, newline='') as f:
        for row in csv.DictReader(f):
            creds[row['Title']] = row['Value']
    return creds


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
                print("WS RAW:", message)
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
                    'vol_traded_today': v.get('volume') or v.get('v'),
                    'last_traded_time': v.get('tt') or v.get('exch_time') or v.get('et') or v.get('t'),
                    'bid_size': v.get('bidqty') or v.get('bq'),
                    'ask_size': v.get('askqty') or v.get('aq'),
                    'ask_price': v.get('ask') or v.get('sp'),
                    'bid_price': v.get('bid') or v.get('bp'),
                    'last_traded_qty': v.get('ltq'),
                    'tot_buy_qty': v.get('tbq'),
                    'tot_sell_qty': v.get('tsq'),
                    'avg_trade_price': v.get('ap'),
                }
                # Also copy any remaining keys under 'v'
                for k, val in v.items():
                    if k not in payload:
                        payload[k] = val
                tick_store.add(sym, payload)
                print(f"Received tick: {sym} = {payload.get('ltp')}")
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


# Start background thread immediately when server launches
_bg_started = True
Thread(target=start_fyers_ws, daemon=True).start()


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


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=8000, debug=False)


