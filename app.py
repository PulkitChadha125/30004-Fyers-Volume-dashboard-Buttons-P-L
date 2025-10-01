import time
import requests
import streamlit as st


BACKEND = "http://127.0.0.1:8000"


st.set_page_config(page_title="Execution", layout="wide")

st.markdown(
    """
    <style>
    :root { --blue:#2fb1ff; --teal:#44e0e0; --bg:#0f1115; --card:#151923; --text:#e7eef7; --muted:#9bb0c8; --green:#32d296; --red:#ff4d4f; }
    .stApp { background: var(--bg); color: var(--text); }
    .st-emotion-cache-16idsys p { margin: 0; }
    .st-emotion-cache-1r4qj8v { padding-top: 0; }
    .btn-row { display:flex; gap:10px; align-items:center; justify-content:flex-start; margin-top: 2px; }
    .btn { padding:12px 22px; min-width:92px; border-radius:10px; text-decoration:none; color:#ffffff !important; display:inline-block; font-weight:700; text-align:center; }
    .btn:link, .btn:visited, .btn:hover, .btn:active { color:#ffffff !important; text-decoration:none; }
    .btn-buy { background: var(--green); }
    .btn-sell { background: var(--red); }
    .btn-place { background: var(--blue); }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("Execution")

with st.container():
    st.subheader("Zone Settings")
    col1, col2, col3 = st.columns([1,1,1])
    with col1:
        symbol = st.selectbox("Symbol", ["NIFTY", "BANKNIFTY", "SENSEX"], index=0)

    st.caption("Volume Zones")
    z1c1, z1c2, z1c3, z1c4, z1c5 = st.columns(5)
    zones = []
    for i, c in enumerate([z1c1, z1c2, z1c3, z1c4, z1c5], start=1):
        with c:
            st.markdown(f"**Zone {i}**")
            low = st.number_input(f"Low {i}", key=f"zl{i}", value=0, label_visibility="collapsed")
            high = None
            if i != 5:
                high = st.number_input(f"High {i}", key=f"zh{i}", value=0, label_visibility="collapsed")
            zones.append((low, high))

st.divider()

st.subheader("Order Placement")
# Row 1
c1 = st.columns([1,2,1.6,1,1.2,1.2,2,1,1])
with c1[0]: seg0 = st.selectbox("Seg 0", ["NSE","BSE"], key="seg0")
with c1[1]: sym0 = st.text_input("Symbol 0", key="sym0", placeholder="Symbol")
with c1[2]: exp0 = st.date_input("Expiry 0", key="exp0")
with c1[3]: ctype0 = st.selectbox("Type 0", ["CE","PE"], key="ctype0")
with c1[4]: strike0 = st.text_input("Strike 0", key="strike0", placeholder="Strike")
with c1[5]: sl0 = st.number_input("SL 0", key="sl0", value=0, placeholder="Stoploss")
with c1[6]:
    tcol0 = st.columns([3,1])
    with tcol0[0]: tgt0 = st.number_input("Target 0", key="tgt0", value=0)
    with tcol0[1]: tgtu0 = st.selectbox("Calc Type 0", ["pts","%","INR"], key="tgtu0")
with c1[7]:
    st.markdown("<div class='btn-row'><a class='btn btn-buy'>Buy</a></div>", unsafe_allow_html=True)
with c1[8]:
    st.markdown("<div class='btn-row'><a class='btn btn-sell'>Sell</a></div>", unsafe_allow_html=True)

# Row 2
c2 = st.columns([1,2,1.6,1,1.2,1.2,2,1,1])
with c2[0]: seg1 = st.selectbox("Seg 1", ["NSE","BSE"], key="seg1")
with c2[1]: sym1 = st.text_input("Symbol 1", key="sym1", placeholder="Symbol")
with c2[2]: exp1 = st.date_input("Expiry 1", key="exp1")
with c2[3]: ctype1 = st.selectbox("Type 1", ["CE","PE"], key="ctype1")
with c2[4]: strike1 = st.text_input("Strike 1", key="strike1", placeholder="Strike")
with c2[5]: sl1 = st.number_input("SL 1", key="sl1", value=0, placeholder="Stoploss")
with c2[6]:
    tcol1 = st.columns([3,1])
    with tcol1[0]: tgt1 = st.number_input("Target 1", key="tgt1", value=0)
    with tcol1[1]: tgtu1 = st.selectbox("Calc Type 1", ["pts","%","INR"], key="tgtu1")
with c2[7]:
    st.markdown("<div class='btn-row'><a class='btn btn-buy'>Buy</a></div>", unsafe_allow_html=True)
with c2[8]:
    st.markdown("<div class='btn-row'><a class='btn btn-sell'>Sell</a></div>", unsafe_allow_html=True)

# Place Both button for upper 2 rows (0 & 1)
pb_upper = st.columns([9, 3.2])
with pb_upper[1]:
    st.markdown("<div class='btn-row'><a class='btn btn-place'>Place Both (Rows 0 & 1)</a></div>", unsafe_allow_html=True)

# Row 3
c3 = st.columns([1,2,1.6,1,1.2,1.2,2,1,1])
with c3[0]: seg2 = st.selectbox("Seg 2", ["NSE","BSE"], key="seg2")
with c3[1]: sym2 = st.text_input("Symbol 2", key="sym2", placeholder="Symbol")
with c3[2]: exp2 = st.date_input("Expiry 2", key="exp2")
with c3[3]: ctype2 = st.selectbox("Type 2", ["CE","PE"], key="ctype2")
with c3[4]: strike2 = st.text_input("Strike 2", key="strike2", placeholder="Strike")
with c3[5]: sl2 = st.number_input("SL 2", key="sl2", value=0, placeholder="Stoploss")
with c3[6]:
    tcol2 = st.columns([3,1])
    with tcol2[0]: tgt2 = st.number_input("Target 2", key="tgt2", value=0)
    with tcol2[1]: tgtu2 = st.selectbox("Calc Type 2", ["pts","%","INR"], key="tgtu2")
with c3[7]:
    st.markdown("<div class='btn-row'><a class='btn btn-buy'>Buy</a></div>", unsafe_allow_html=True)
with c3[8]:
    st.markdown("<div class='btn-row'><a class='btn btn-sell'>Sell</a></div>", unsafe_allow_html=True)

# Row 4
c4 = st.columns([1,2,1.6,1,1.2,1.2,2,1,1])
with c4[0]: seg3 = st.selectbox("Seg 3", ["NSE","BSE"], key="seg3")
with c4[1]: sym3 = st.text_input("Symbol 3", key="sym3", placeholder="Symbol")
with c4[2]: exp3 = st.date_input("Expiry 3", key="exp3")
with c4[3]: ctype3 = st.selectbox("Type 3", ["CE","PE"], key="ctype3")
with c4[4]: strike3 = st.text_input("Strike 3", key="strike3", placeholder="Strike")
with c4[5]: sl3 = st.number_input("SL 3", key="sl3", value=0, placeholder="Stoploss")
with c4[6]:
    tcol3 = st.columns([3,1])
    with tcol3[0]: tgt3 = st.number_input("Target 3", key="tgt3", value=0)
    with tcol3[1]: tgtu3 = st.selectbox("Calc Type 3", ["pts","%","INR"], key="tgtu3")
with c4[7]:
    st.markdown("<div class='btn-row'><a class='btn btn-buy'>Buy</a></div>", unsafe_allow_html=True)
with c4[8]:
    st.markdown("<div class='btn-row'><a class='btn btn-sell'>Sell</a></div>", unsafe_allow_html=True)

# Place Both button for lower 2 rows (2 & 3)
pb_lower = st.columns([9, 3.2])
with pb_lower[1]:
    st.markdown("<div class='btn-row'><a class='btn btn-place'>Place Both (Rows 2 & 3)</a></div>", unsafe_allow_html=True)

st.divider()

lcol, rcol = st.columns([1,3])
with lcol:
    if st.button("Start Scanner"):
        try:
            requests.post(f"{BACKEND}/start_scanner", data={"symbol": symbol}, timeout=5)
        except Exception:
            st.error("Backend not reachable. Start server.py")

with rcol:
    st.markdown("#### Live Feed (last 10)")
    ph = st.empty()

    def render():
        try:
            # Map UI symbol to backend index symbol automatically
            data = requests.get(f"{BACKEND}/ticks", params={"symbol": symbol}, timeout=5).json()
        except Exception:
            data = []
        rows = [f"<li><span style='color:#44e0e0'>{r.get('symbol')}</span> <b>{r.get('ltp','')}</b> <span style='color:#9bb0c8'>{r.get('ts','')}</span></li>" for r in data]
        ph.markdown("<ul style='padding-left:16px'>" + "".join(rows) + "</ul>", unsafe_allow_html=True)

    # Auto-kick backend to start on app open
    try:
        requests.post(f"{BACKEND}/start_scanner", data={"symbol": symbol}, timeout=2)
    except Exception:
        pass

    # Show backend status
    try:
        status = requests.get(f"{BACKEND}/status", timeout=2).json()
        st.caption(f"Backend status: login={'OK' if status.get('fyers_logged_in') else '...'} ws={'OK' if status.get('ws_connected') else '...'}")
    except Exception:
        st.caption("Backend status: offline")

    render()
    # simple auto-refresh while app is open
    st.sidebar.caption("Feed auto-refresh every second")
    for _ in range(0):
        time.sleep(1)
        render()


