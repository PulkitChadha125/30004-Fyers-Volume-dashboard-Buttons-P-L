import pandas as pd
import datetime  # full module
import json
import requests

# from datetime import datetime, timedelta
import time
import traceback
import sys
from FyresIntegration import *
from datetime import datetime, timedelta

# https://api-t1.fyers.in/api/v3/generate-authcode?client_id=9Z1CPDN4XR-100&redirect_uri=https://www.google.co.in/&response_type=code&state=sample_state

def normalize_time_to_timeframe(current_time, timeframe_minutes):
    """
    Normalize time to the specified timeframe interval.
    
    Args:
        current_time: datetime object (current time)
        timeframe_minutes: int (timeframe in minutes, e.g., 5 for 5-minute intervals)
    
    Returns:
        datetime: normalized time rounded down to the nearest timeframe interval
    """
    # Calculate how many complete timeframe intervals have passed
    intervals_passed = current_time.minute // timeframe_minutes
    
    # Calculate the normalized minute (round down to nearest timeframe)
    normalized_minute = intervals_passed * timeframe_minutes
    
    # Create normalized time (set seconds and microseconds to 0)
    normalized_time = current_time.replace(
        minute=normalized_minute, 
        second=0, 
        microsecond=0
    )
    
    return normalized_time



def get_api_credentials_Fyers():
    credentials_dict_fyers = {}
    try:
        df = pd.read_csv('FyersCredentials.csv')
        for index, row in df.iterrows():
            title = row['Title']
            value = row['Value']
            credentials_dict_fyers[title] = value
    except pd.errors.EmptyDataError:
        print("The CSV FyersCredentials.csv file is empty or has no data.")
    except FileNotFoundError:
        print("The CSV FyersCredentials.csv file was not found.")
    except Exception as e:
        print("An error occurred while reading the CSV FyersCredentials.csv file:", str(e))
    return credentials_dict_fyers

#get equity symbols
def get_equity_symbols():
    url = "https://public.fyers.in/sym_details/NSE_CM_sym_master.json"
    response = requests.get(url)
    data = response.json()
    df = pd.DataFrame.from_dict(data, orient='index')
    return df



def delete_file_contents(file_name):
    try:
        # Open the file in write mode, which truncates it (deletes contents)
        with open(file_name, 'w') as file:
            file.truncate(0)
        print(f"Contents of {file_name} have been deleted.")
    except FileNotFoundError:
        print(f"File {file_name} not found.")
    except Exception as e:
        print(f"An error occurred: {str(e)}")

          

def write_to_order_logs(message):
    with open('OrderLog.txt', 'a') as file:  # Open the file in append mode
        file.write(message + '\n')

def _parse_time_cell(value):
    try:
        import pandas as pd
        if pd.isna(value):
            return None
    except Exception:
        pass

    s = str(value).strip()
    if not s:
        return None
    if s.endswith('.0'):
        s = s[:-2]
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(s, fmt).time()
        except Exception:
            continue
    try:
        import pandas as pd
        return pd.to_datetime(s).time()
    except Exception:
        return None

def _parse_date_ddmmyyyy(value):
    s = str(value).strip() if value is not None else ""
    if s.endswith('.0'):
        s = s[:-2]
    try:
        return datetime.strptime(s, '%d-%m-%Y')
    except Exception:
        try:
            import pandas as pd
            return pd.to_datetime(s, dayfirst=True)
        except Exception:
            return None


def get_user_settings():
    global result_dict, instrument_id_list, Equity_instrument_id_list, Future_instrument_id_list, FyerSymbolList
    from datetime import datetime
    import pandas as pd

    delete_file_contents("OrderLog.txt")

    try:
        csv_path = 'TradeSettings.csv'
        df = pd.read_csv(csv_path)
        df.columns = df.columns.str.strip()

        result_dict = {}
        FyerSymbolList = []

        for index, row in df.iterrows():
            try:
                # --- Read raw values from CSV (no forced casting as per your preference) ---
                symbol     = str(row.get('Symbol', '')).strip()
                expiry     = row.get('EXPIERY')  # 'dd-mm-YYYY' expected
                
                # --- Build Fyers symbol for Weekly/Monthly options (only if expiry present) ---
                fyers_symbol = None
                if pd.notna(expiry):
                    expiry_str = str(expiry).strip()
                    # e.g., '29-05-2025' -> '25MAY'
                    expiry_date = datetime.strptime(expiry_str, '%d-%m-%Y')
                    new_date_string = expiry_date.strftime('%y%b').upper()
                    fyers_symbol = f"NSE:{symbol}{new_date_string}FUT"
                    if symbol == "SENSEX":
                        fyers_symbol = f"BSE:{symbol}{new_date_string}FUT"
                    print(f"fyers_symbol: {fyers_symbol}")
                    
                # --- Build symbol_dict (no extra casting for your fields) ---
                symbol_dict = {
                    "Symbol": symbol,
                    "fyers_symbol": fyers_symbol,
                    "Expiry": expiry,
                    
                }

                if fyers_symbol:
                    FyerSymbolList.append(fyers_symbol)

            except Exception as row_e:
                print(f"[Row {index}] Skipped due to error: {row_e}")

        print("result_dict: ", result_dict)
        print("-" * 50)

    except Exception as e:
        print("Error happened in fetching symbol", str(e))



if __name__ == "__main__":
    # # Initialize settings and credentials
    #   # <-- Add this line
    credentials_dict_fyers = get_api_credentials_Fyers()
    redirect_uri = credentials_dict_fyers.get('redirect_uri')
    client_id = credentials_dict_fyers.get('client_id')
    secret_key = credentials_dict_fyers.get('secret_key')
    grant_type = credentials_dict_fyers.get('grant_type')
    response_type = credentials_dict_fyers.get('response_type')
    state = credentials_dict_fyers.get('state')
    TOTP_KEY = credentials_dict_fyers.get('totpkey')
    FY_ID = credentials_dict_fyers.get('FY_ID')
    PIN = credentials_dict_fyers.get('PIN')
        # Automated login and initialization steps
    automated_login(client_id=client_id, redirect_uri=redirect_uri, secret_key=secret_key, FY_ID=FY_ID,
                                        PIN=PIN, TOTP_KEY=TOTP_KEY)
    get_user_settings()

    # websocket connection
    fyres_websocket(FyerSymbolList)
    print("FyerSymbolList: ", FyerSymbolList)
    
    
