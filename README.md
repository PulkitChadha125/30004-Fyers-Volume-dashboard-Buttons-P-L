# Fyers Volume Dashboard with P&L Management

A comprehensive trading dashboard for Fyers API integration with real-time volume analysis, order placement, and position management.

## 🚀 Features

### 📊 Real-time Volume Analysis
- **5 Zone Dashboards**: Classify trades based on Last Traded Quantity (LTQ)
- **Live Data Feed**: Real-time market data from Fyers WebSocket
- **Sound Alerts**: Audio notifications when records appear in zones
- **Visual Indicators**: Highlighted new entries with pulse animations

### 💼 Order Management
- **4 Order Placement Rows**: Support for multiple simultaneous orders
- **Multiple Calculation Types**:
  - **POINTS**: Fixed point-based stoploss/target
  - **PERCENTAGE**: Percentage-based stoploss/target  
  - **INR**: Unrealized P&L based stoploss/target
- **Individual & Batch Orders**: Single orders or "Place Both" functionality
- **Real-time Monitoring**: Automatic stoploss/target execution

### 📈 Position Management
- **Net Position Dashboard**: Real-time position tracking
- **Individual Exit Buttons**: Close specific positions
- **Square Up All**: Close all positions with one click
- **P&L Tracking**: Live unrealized profit/loss monitoring

### 🔧 Technical Features
- **Fyers API Integration**: Complete login and WebSocket connectivity
- **Symbol Construction**: Automatic futures and options symbol building
- **Weekly/Monthly Expiry**: Support for both expiry types
- **Trade Monitoring**: Background monitoring with automatic exits
- **Comprehensive Logging**: All actions logged to OrderLog.txt

## 🛠️ Installation

### Prerequisites
- Python 3.8+
- Fyers API credentials
- Virtual environment (recommended)

### Setup
1. **Clone the repository**:
   ```bash
   git clone https://github.com/PulkitChadha125/30004-Fyers-Volume-dashboard-Buttons-P-L.git
   cd 30004-Fyers-Volume-dashboard-Buttons-P-L
   ```

2. **Create virtual environment**:
   ```bash
   python -m venv .venv
   .venv\Scripts\activate  # Windows
   # or
   source .venv/bin/activate  # Linux/Mac
   ```

3. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure credentials**:
   - Update `FyersCredentials.csv` with your API credentials
   - Update `TradeSettings.csv` with your trading symbols

5. **Run the application**:
   ```bash
   python server.py
   ```

6. **Access the dashboard**:
   - Open browser to `http://127.0.0.1:8000`

## 📋 Configuration

### FyersCredentials.csv
```csv
client_id,your_client_id
secret_key,your_secret_key
redirect_uri,your_redirect_uri
response_type,code
grant_type,authorization_code
```

### TradeSettings.csv
```csv
Symbol,EXPIERY
NIFTY,31-10-2025
BANKNIFTY,31-10-2025
SENSEX,31-10-2025
```

## 🎯 Usage

### Zone Settings
1. **Select Symbol**: Choose from NIFTY, BANKNIFTY, SENSEX
2. **Set Volume Zones**: Configure Low/High thresholds for each zone
3. **Start Scanner**: Begin real-time data monitoring

### Order Placement
1. **Fill Order Details**:
   - Segment (NSE/BSE)
   - Symbol, Expiry, Lot Size
   - Contract Type (CE/PE), Strike
   - Stoploss, Target values
   - Calculation Type (POINTS/PERCENTAGE/INR)
   - Expiry Type (MONTHLY/WEEKLY)

2. **Place Orders**:
   - Individual Buy/Sell buttons
   - "Place Both" for paired orders
   - Automatic monitoring and exit

### Position Management
1. **View Positions**: Switch to "Net Position" tab
2. **Monitor P&L**: Real-time unrealized profit/loss
3. **Exit Positions**: Individual or bulk exit options

## 🔧 Calculation Types

### POINTS
- **Input**: `stoploss = 10`, `target = 20`
- **Logic**: Fixed point difference from entry price
- **Example**: Entry ₹100 → SL ₹90, TP ₹120

### PERCENTAGE
- **Input**: `stoploss = 5`, `target = 10`
- **Logic**: Percentage of entry price
- **Example**: Entry ₹100 → SL ₹95, TP ₹110

### INR
- **Input**: `stoploss = 50`, `target = 50`
- **Logic**: Based on unrealized P&L amounts
- **Example**: Close when P&L reaches +₹50 (target) or -₹50 (stoploss)

## 📁 Project Structure

```
30004-Fyers-Volume-dashboard-Buttons-P-L/
├── server.py                 # Main Flask application
├── FyresIntegration.py       # Fyers API integration
├── templates/
│   └── index.html           # Dashboard UI
├── FyersCredentials.csv     # API credentials
├── TradeSettings.csv        # Trading symbols
├── OrderLog.txt            # Trade execution logs
├── requirements.txt        # Python dependencies
└── README.md              # This file
```

## 🔄 Real-time Features

### Volume Zone Classification
- **Zone 1**: `low1 ≤ LTQ < high1`
- **Zone 2**: `low2 ≤ LTQ < high2`
- **Zone 3**: `low3 ≤ LTQ < high3`
- **Zone 4**: `low4 ≤ LTQ < high4`
- **Zone 5**: `LTQ ≥ low5`

### Sound Alerts
- **Zone 1**: High pitch (800Hz → 1000Hz)
- **Zone 2**: Medium-high pitch (600Hz → 800Hz)
- **Zone 3**: Medium pitch (400Hz → 600Hz)
- **Zone 4**: Lower pitch (300Hz → 500Hz)
- **Zone 5**: Lowest pitch (200Hz → 400Hz)

## 🚨 Important Notes

- **Market Hours**: Ensure Fyers API is accessible during market hours
- **Credentials**: Keep your API credentials secure
- **Testing**: Test with small quantities first
- **Monitoring**: Always monitor your positions and trades

## 📝 Logging

All trading activities are logged to `OrderLog.txt`:
- Order placements
- Trade exits (stoploss/target)
- Position changes
- Error messages

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Test thoroughly
5. Submit a pull request

## 📄 License

This project is for educational and personal use. Please ensure compliance with Fyers API terms of service.

## ⚠️ Disclaimer

This software is for educational purposes only. Trading involves risk. Use at your own discretion. The authors are not responsible for any financial losses.

## 📞 Support

For issues and questions:
- Create an issue on GitHub
- Check the logs in `OrderLog.txt`
- Verify API credentials and connectivity

---

**Happy Trading! 📈**
