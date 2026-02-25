# -*- coding: utf-8 -*-
import csv
import datetime
import os
import threading
import time

import tkinter as tk
from tkinter import ttk

import mplfinance as mpf
import pandas as pd
import pandas_ta as ta
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from plyer import notification
import winsound

from metalsdev_provider import MetalsDevFeed

APP_NAME = "GoldAI Institutional (XAU/CHF – API)"
DISPLAY_CURRENCY = "CHF"
SAVE_DIR = os.path.abspath(os.path.dirname(__file__))
ALERT_CSV = os.path.join(SAVE_DIR, "GoldAI_alerts.csv")

TIMEFRAMES = ["5m", "15m", "30m", "1h"]
START_TF = "30m"

UI_REFRESH_MS = 1000

# Parametry inspirowane Twoim cBotem (bardziej defensywne wejścia)
EMA_TREND_PERIOD = 200
EMA_EXIT_PERIOD = 50
ADX_PERIOD = 14
ATR_PERIOD = 14
MIN_ADX = 25
MAX_ATR_PERCENT = 1.2
MAX_ENTRY_BAR_JUMP_ATR = 2.5
MIN_TREND_DISTANCE_ATR = 0.2
USE_EMA_SLOPE_FILTER = False
MIN_EMA_SLOPE_ATR = 0.03
USE_DI_SEPARATION_FILTER = True
MIN_DI_DIFFERENCE = 5.0

SIGNAL_CONFIRM_BARS = 2
COOLDOWN_BARS_AFTER_SIGNAL = 1
MAX_SIGNALS_PER_DAY = 2
MIN_SCORE_TO_TRADE = 80
MIN_SIGNAL_GAP = 20

# --- Feed (poll co 10s) ---
feed = MetalsDevFeed(poll_seconds=10)

# --- shared ---
lock = threading.Lock()
shared = {
    "tf": START_TF,
    "price": None,
    "status": "Start...",
    "df": pd.DataFrame(),
    "decision": "CZEKAJ",
    "score": 0.0,
    "why": [],
    "last_alert": "",
    "pending_signal": "CZEKAJ",
    "pending_count": 0,
    "last_signal_ts": None,
    "last_processed_bar_ts": None,
    "day_key": None,
    "signals_today": 0,
}


def send_alert(title: str, body: str, sound: bool = True):
    if sound:
        try:
            winsound.Beep(650, 250)
        except Exception:
            pass
    try:
        notification.notify(title="GoldAI", message=f"{title}\n{body}", timeout=6)
    except Exception:
        pass
    exists = os.path.exists(ALERT_CSV)
    with open(ALERT_CSV, "a", newline="", encoding="utf-8") as file_handle:
        writer = csv.writer(file_handle)
        if not exists:
            writer.writerow(["Data", "Tytuł", "Treść"])
        writer.writerow([datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), title, body])


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["rsi14"] = ta.rsi(df["close"], length=14)
    df["ema_trend"] = ta.ema(df["close"], length=EMA_TREND_PERIOD)
    df["ema_exit"] = ta.ema(df["close"], length=EMA_EXIT_PERIOD)
    macd = ta.macd(df["close"], fast=12, slow=26, signal=9)
    df["macd"] = macd.iloc[:, 0]
    df["macd_sig"] = macd.iloc[:, 1]
    bb = ta.bbands(df["close"], length=20, std=2.0)
    df["bb_u"] = bb.iloc[:, 0]
    df["bb_m"] = bb.iloc[:, 1]
    df["bb_l"] = bb.iloc[:, 2]

    df["atr14"] = ta.atr(df["high"], df["low"], df["close"], length=ATR_PERIOD)
    adx = ta.adx(df["high"], df["low"], df["close"], length=ADX_PERIOD)
    df["adx14"] = adx.iloc[:, 0]
    df["di_plus"] = adx.iloc[:, 1]
    df["di_minus"] = adx.iloc[:, 2]
    return df


def decision_from(df_ind: pd.DataFrame):
    df_ind = df_ind.dropna()
    min_bars = max(EMA_TREND_PERIOD + 2, 220)
    if len(df_ind) < min_bars:
        return "CZEKAJ", 0.0, [f"Za mało świec do analizy (min. {min_bars}). Jest: {len(df_ind)}."]

    last = df_ind.iloc[-1]
    prev = df_ind.iloc[-2]

    close = float(last["close"])
    prev_close = float(prev["close"])
    rsi = float(last["rsi14"])
    ema_trend = float(last["ema_trend"])
    ema_trend_prev = float(prev["ema_trend"])
    ema_exit = float(last["ema_exit"])
    macd = float(last["macd"])
    macd_sig = float(last["macd_sig"])
    bb_l = float(last["bb_l"])
    bb_u = float(last["bb_u"])
    atr14 = float(last["atr14"])
    adx14 = float(last["adx14"])
    di_plus = float(last["di_plus"])
    di_minus = float(last["di_minus"])

    why = []
    long_pts = 0.0
    short_pts = 0.0

    if close > ema_trend:
        long_pts += 30
        why.append("✔ Trend: cena > EMA trend")
    else:
        short_pts += 30
        why.append("✔ Trend: cena < EMA trend")

    if close > ema_exit:
        long_pts += 15
        why.append("✔ Cena > EMA exit")
    else:
        short_pts += 15
        why.append("✔ Cena < EMA exit")

    if macd > macd_sig:
        long_pts += 15
        why.append("✔ MACD > sygnał")
    else:
        short_pts += 15
        why.append("✔ MACD < sygnał")

    if di_plus > di_minus:
        long_pts += 20
        why.append("✔ DI+ > DI-")
    else:
        short_pts += 20
        why.append("✔ DI- > DI+")

    why.append(f"• RSI: {rsi:.1f}")
    if rsi < 30:
        long_pts += 10
        why.append("✔ RSI < 30 (wyprzedanie)")
    elif rsi > 70:
        short_pts += 10
        why.append("✔ RSI > 70 (wykupienie)")

    if close <= bb_l:
        long_pts += 10
        why.append("✔ Cena przy dolnym Bollinger")
    elif close >= bb_u:
        short_pts += 10
        why.append("✔ Cena przy górnym Bollinger")

    score = max(long_pts, short_pts)
    signal_gap = abs(long_pts - short_pts)
    atr_pct = (atr14 / close) * 100 if close else 0.0
    entry_bar_jump_atr = abs(close - prev_close) / atr14 if atr14 else 0.0
    trend_distance_atr = abs(close - ema_trend) / atr14 if atr14 else 0.0
    ema_slope_atr = (ema_trend - ema_trend_prev) / atr14 if atr14 else 0.0
    di_diff = abs(di_plus - di_minus)

    if atr_pct > MAX_ATR_PERCENT:
        action = "CZEKAJ"
        why.append(f"⚠ Zmienność za wysoka (ATR/Close: {atr_pct:.2f}% > {MAX_ATR_PERCENT:.2f}%).")
    elif adx14 < MIN_ADX:
        action = "CZEKAJ"
        why.append(f"⚠ Trend zbyt słaby (ADX: {adx14:.1f} < {MIN_ADX}).")
    elif entry_bar_jump_atr > MAX_ENTRY_BAR_JUMP_ATR:
        action = "CZEKAJ"
        why.append(f"⚠ Za duży skok świecy (|Δ|/ATR: {entry_bar_jump_atr:.2f}).")
    elif trend_distance_atr < MIN_TREND_DISTANCE_ATR:
        action = "CZEKAJ"
        why.append(f"⚠ Cena za blisko trendu (dist/ATR: {trend_distance_atr:.2f}).")
    elif USE_EMA_SLOPE_FILTER and abs(ema_slope_atr) < MIN_EMA_SLOPE_ATR:
        action = "CZEKAJ"
        why.append(f"⚠ Za płaski trend EMA (slope/ATR: {ema_slope_atr:.3f}).")
    elif USE_DI_SEPARATION_FILTER and di_diff < MIN_DI_DIFFERENCE:
        action = "CZEKAJ"
        why.append(f"⚠ DI za blisko siebie (różnica: {di_diff:.2f}).")
    elif score < MIN_SCORE_TO_TRADE:
        action = "CZEKAJ"
        why.append(f"⚠ Wynik poniżej progu wejścia ({MIN_SCORE_TO_TRADE}%).")
    elif signal_gap < MIN_SIGNAL_GAP:
        action = "CZEKAJ"
        why.append(f"⚠ Konflikt sygnałów (przewaga tylko {signal_gap:.0f} pkt).")
    else:
        action = "KUP" if long_pts > short_pts else "SPRZEDAJ"

    why.append(f"• Wynik: {score:.0f}%")
    why.append(f"• ADX14: {adx14:.1f}")
    why.append(f"• ATR14/Close: {atr_pct:.2f}%")
    why.append(f"• Jump/ATR: {entry_bar_jump_atr:.2f}")
    why.append(f"• DistTrend/ATR: {trend_distance_atr:.2f}")
    why.append(f"• DI diff: {di_diff:.2f}")
    return action, float(score), why


def engine_loop():
    while True:
        with lock:
            tf = shared["tf"]

        price = feed.get_last_price()
        df = feed.get_candles(tf=tf, limit=500)
        status = feed.status

        if df is None or df.empty:
            with lock:
                shared["price"] = price
                shared["df"] = pd.DataFrame()
                shared["status"] = f"Status: {status} | Brak świec (czekam na ticki)..."
                shared["decision"] = "CZEKAJ"
                shared["score"] = 0.0
                shared["why"] = ["Brak danych do wykresu: poczekaj chwilę aż zbierze ticki."]
            time.sleep(1)
            continue

        df_ind = compute_indicators(df)
        action, score, why = decision_from(df_ind)

        last_ts = df.index[-1]
        day_key = last_ts.date()

        with lock:
            # reset limitu dziennego
            if shared["day_key"] != day_key:
                shared["day_key"] = day_key
                shared["signals_today"] = 0

            last_processed_bar_ts = shared["last_processed_bar_ts"]
            is_new_bar = last_processed_bar_ts != last_ts
            if is_new_bar:
                shared["last_processed_bar_ts"] = last_ts

            pending_signal = shared["pending_signal"]
            pending_count = shared["pending_count"]
            last_signal_ts = shared["last_signal_ts"]
            signals_today = shared["signals_today"]

            # Potwierdzenie liczymy TYLKO na nowej świecy
            if is_new_bar:
                if action != "CZEKAJ":
                    if pending_signal == action:
                        pending_count += 1
                    else:
                        pending_signal = action
                        pending_count = 1
                else:
                    pending_signal = "CZEKAJ"
                    pending_count = 0

            can_alert = False
            if is_new_bar and action != "CZEKAJ" and pending_count >= SIGNAL_CONFIRM_BARS:
                if signals_today >= MAX_SIGNALS_PER_DAY:
                    why.append(f"⚠ Limit sygnałów dziennie osiągnięty ({MAX_SIGNALS_PER_DAY}).")
                else:
                    if last_signal_ts is None:
                        can_alert = True
                    else:
                        bars_since_signal = int((df.index > last_signal_ts).sum())
                        can_alert = bars_since_signal >= COOLDOWN_BARS_AFTER_SIGNAL
                        if not can_alert:
                            why.append(
                                f"⚠ Cooldown po sygnale: {bars_since_signal}/{COOLDOWN_BARS_AFTER_SIGNAL} świec."
                            )

            if can_alert:
                key = f"{tf}|{action}|{int(score)}|{last_ts}"
                if shared["last_alert"] != key:
                    shared["last_alert"] = key
                    shared["last_signal_ts"] = last_ts
                    shared["signals_today"] = signals_today + 1
                    send_alert(
                        f"POTWIERDZONY ({tf}) – {action}",
                        f"Pewność: {score:.0f}% | Potwierdzenie: {pending_count} świece | Dzisiaj: {shared['signals_today']}/{MAX_SIGNALS_PER_DAY}",
                    )
                    why.append(f"✅ Sygnał potwierdzony ({pending_count} świece).")

            shared["pending_signal"] = pending_signal
            shared["pending_count"] = pending_count

        with lock:
            shared["price"] = price if price is not None else float(df["close"].iloc[-1])
            shared["df"] = df
            shared["status"] = f"Status: {status} | Ostatnia świeca: {df.index[-1]} | Sygnały dziś: {shared['signals_today']}/{MAX_SIGNALS_PER_DAY}"
            shared["decision"] = action
            shared["score"] = score
            shared["why"] = why

        time.sleep(1)


# ================= GUI =================
root = tk.Tk()
root.title(APP_NAME)
root.geometry("1500x860")
root.configure(bg="#0b0b0b")

style = ttk.Style()
try:
    style.theme_use("clam")
except Exception:
    pass

left = tk.Frame(root, bg="#0b0b0b", width=520)
left.pack(side=tk.LEFT, fill=tk.Y)

right = tk.Frame(root, bg="#0b0b0b")
right.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

lbl_price = tk.Label(left, text=f"--- {DISPLAY_CURRENCY}", fg="gold", bg="#0b0b0b", font=("Consolas", 42, "bold"))
lbl_price.pack(pady=(18, 6))

lbl_dec = tk.Label(left, text="CZEKAJ", fg="#ffaa55", bg="#0b0b0b", font=("Arial", 26, "bold"))
lbl_dec.pack(pady=(0, 6))

lbl_status = tk.Label(left, text="Status: ---", fg="#cccccc", bg="#0b0b0b", font=("Arial", 10))
lbl_status.pack(pady=(0, 10))

tf_frame = tk.Frame(left, bg="#0b0b0b")
tf_frame.pack(pady=(4, 10), fill=tk.X)
tk.Label(tf_frame, text="Interwał:", fg="#dddddd", bg="#0b0b0b").pack(side=tk.LEFT, padx=(6, 6))
cb_tf = ttk.Combobox(tf_frame, values=TIMEFRAMES, width=8, state="readonly")
cb_tf.set(START_TF)
cb_tf.pack(side=tk.LEFT)

why_box = tk.LabelFrame(left, text="Dlaczego", fg="#f2f2f2", bg="#0b0b0b", font=("Arial", 10, "bold"))
why_box.pack(padx=8, pady=(6, 10), fill=tk.BOTH, expand=True)
txt = tk.Text(
    why_box,
    height=10,
    wrap="word",
    bg="#0b0b0b",
    fg="#e6e6e6",
    insertbackground="#e6e6e6",
)
txt.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

fig = Figure(figsize=(10, 6))
ax = fig.add_subplot(111)
canvas = FigureCanvasTkAgg(fig, master=right)
canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

mpf_style = mpf.make_mpf_style(
    base_mpf_style="yahoo",
    rc={
        "axes.facecolor": "#0b0b0b",
        "figure.facecolor": "#0b0b0b",
        "axes.labelcolor": "#dddddd",
        "xtick.color": "#bbbbbb",
        "ytick.color": "#bbbbbb",
    },
)


def gui_loop():
    with lock:
        shared["tf"] = cb_tf.get()
        tf = shared["tf"]
        price = shared.get("price")
        dec = shared.get("decision", "CZEKAJ")
        score = shared.get("score", 0.0)
        status = shared.get("status", "---")
        df = shared.get("df")
        why = shared.get("why", [])

    if price is not None:
        lbl_price.config(
            text=f"{price:,.2f} {DISPLAY_CURRENCY}".replace(",", " ").replace(".", ",")
        )
    else:
        lbl_price.config(text=f"--- {DISPLAY_CURRENCY}")

    if dec == "KUP":
        lbl_dec.config(text=f"KUP  ({score:.0f}%)", fg="#00ff88")
    elif dec == "SPRZEDAJ":
        lbl_dec.config(text=f"SPRZEDAJ  ({score:.0f}%)", fg="#ff5555")
    else:
        lbl_dec.config(text="CZEKAJ", fg="#ffaa55")

    lbl_status.config(text=status)

    txt.delete("1.0", tk.END)
    txt.insert(tk.END, "\n".join(why[:25]))

    ax.clear()
    if df is not None and isinstance(df, pd.DataFrame) and not df.empty:
        plot_df = df.tail(160).copy()
        plot_df.columns = [c.capitalize() for c in plot_df.columns]
        mpf.plot(plot_df, type="candle", ax=ax, style=mpf_style, show_nontrading=False)
        ax.set_title(f"XAU/CHF | TF: {tf} | świeczki budowane z ticków API", color="#dddddd")
        ax.tick_params(axis="x", labelrotation=20)
    else:
        ax.text(
            0.02,
            0.95,
            "Wykres: zbieram ticki... (daj 2–3 min)",
            transform=ax.transAxes,
            color="#dddddd",
        )

    canvas.draw()
    root.after(UI_REFRESH_MS, gui_loop)


if __name__ == "__main__":
    if not os.path.exists(ALERT_CSV):
        with open(ALERT_CSV, "w", newline="", encoding="utf-8") as file_handle:
            csv.writer(file_handle).writerow(["Data", "Tytuł", "Treść"])

    # START FEED
    feed.start()

    threading.Thread(target=engine_loop, daemon=True).start()
    gui_loop()
    root.mainloop()
