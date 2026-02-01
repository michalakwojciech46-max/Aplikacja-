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
    df["ema20"] = ta.ema(df["close"], length=20)
    df["ema50"] = ta.ema(df["close"], length=50)
    macd = ta.macd(df["close"], fast=12, slow=26, signal=9)
    df["macd"] = macd.iloc[:, 0]
    df["macd_sig"] = macd.iloc[:, 1]
    bb = ta.bbands(df["close"], length=20, std=2.0)
    df["bb_u"] = bb.iloc[:, 0]
    df["bb_m"] = bb.iloc[:, 1]
    df["bb_l"] = bb.iloc[:, 2]
    return df


def decision_from(df_ind: pd.DataFrame):
    df_ind = df_ind.dropna()
    if len(df_ind) < 60:
        return "CZEKAJ", 0.0, [f"Za mało świec do analizy (min. 60). Jest: {len(df_ind)}."]

    last = df_ind.iloc[-1]
    close = float(last["close"])
    rsi = float(last["rsi14"])
    ema20 = float(last["ema20"])
    ema50 = float(last["ema50"])
    macd = float(last["macd"])
    macd_sig = float(last["macd_sig"])
    bb_l = float(last["bb_l"])
    bb_u = float(last["bb_u"])

    why = []
    long_pts = 0.0
    short_pts = 0.0

    if ema20 > ema50:
        long_pts += 30
        why.append("✔ Trend: EMA20 > EMA50")
    else:
        short_pts += 30
        why.append("✔ Trend: EMA20 < EMA50")

    if macd > macd_sig:
        long_pts += 20
        why.append("✔ MACD > sygnał")
    else:
        short_pts += 20
        why.append("✔ MACD < sygnał")

    why.append(f"• RSI: {rsi:.1f}")
    if rsi < 30:
        long_pts += 20
        why.append("✔ RSI < 30 (wyprzedanie)")
    elif rsi > 70:
        short_pts += 20
        why.append("✔ RSI > 70 (wykupienie)")

    if close <= bb_l:
        long_pts += 15
        why.append("✔ Cena przy dolnym Bollinger")
    elif close >= bb_u:
        short_pts += 15
        why.append("✔ Cena przy górnym Bollinger")

    score = max(long_pts, short_pts)
    if score >= 85:
        action = "KUP" if long_pts > short_pts else "SPRZEDAJ"
    elif score >= 70:
        action = "KUP" if long_pts > short_pts else "SPRZEDAJ"
    else:
        action = "CZEKAJ"

    why.append(f"• Wynik: {score:.0f}%")
    return action, float(score), why


def engine_loop():
    while True:
        with lock:
            tf = shared["tf"]

        price = feed.get_last_price()
        df = feed.get_candles(tf=tf, limit=300)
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

        # decyzje z TF, który wybrałeś
        df_ind = compute_indicators(df)
        action, score, why = decision_from(df_ind)

        # alerty tylko najwyższej jakości
        if action != "CZEKAJ" and score >= 85:
            last_ts = df.index[-1]
            key = f"{tf}|{action}|{int(score)}|{last_ts}"
            with lock:
                if shared["last_alert"] != key:
                    shared["last_alert"] = key
                    send_alert(f"BARDZO SILNY ({tf}) – {action}", f"Pewność: {score:.0f}%")

        with lock:
            shared["price"] = price if price is not None else float(df["close"].iloc[-1])
            shared["df"] = df
            shared["status"] = f"Status: {status} | Ostatnia świeca: {df.index[-1]}"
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
