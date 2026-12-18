# -*- coding: utf-8 -*-
""" """

import platform
import random
import sqlite3
import tkinter as tk
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import matplotlib

matplotlib.use("Agg")  # 背景繪圖，不彈出 Matplotlib 視窗
import matplotlib.pyplot as plt
import pandas as pd

# ========================================================
# 設定區
# ========================================================
DB_PATH = Path(__file__).parent / "bp_records.db"

# ---- 高血壓分級（記錄本，根據居家血壓，單位 mmHg）----
GRADES = [  # (血壓分類, 收縮壓, 舒張壓)
    ("正常", "< 120", "< 80"),
    ("高血壓前期", "120~129", "< 80"),
    ("高血壓第一期", "130~139", "80~89"),
    ("高血壓第二期", ">= 140", ">= 90"),
]
GRADE_SOURCE = (
    "分級依據：2022 年社團法人台灣高血壓學會及中華民國心臟學會發表的高血壓治療指引"
)

LEVELS = [g[0] for g in GRADES]
LEVEL_COLORS = {  # 表格列的底色
    "正常": "#dcfce7",
    "高血壓前期": "#fef9c3",
    "高血壓第一期": "#fed7aa",
    "高血壓第二期": "#fecaca",
}
PERIOD_LABEL = {"AM": "早上", "PM": "晚上"}

# ---- 正確測量血壓（記錄本）----
GUIDE_STEPS = [
    "量血壓前30分鐘，勿抽菸、勿喝含咖啡因或酒精飲料、勿憋尿",
    "坐在背部有支撐的椅子上為佳，雙腳自然著地，左手放置與心臟同高平坦桌面，休息五分鐘",
    "捲起衣袖，並依指示方向將壓脈帶環繞在手肘之上",
    "量測血壓中，勿說話",
]
QUICK_HINT = "量前30分鐘勿抽菸、勿喝含咖啡因或酒精飲料、勿憋尿；坐有支撐的椅子、休息五分鐘；量測中勿說話"


def setup_chinese_font():
    """避免圖表中文變方塊"""
    system = platform.system()
    if system == "Windows":
        fonts = ["Microsoft JhengHei"]
    elif system == "Darwin":
        fonts = ["PingFang TC", "Heiti TC"]
    else:
        fonts = ["Noto Sans CJK TC", "WenQuanYi Zen Hei"]
    plt.rcParams["font.sans-serif"] = fonts + ["sans-serif"]
    plt.rcParams["axes.unicode_minus"] = False


setup_chinese_font()


# ========================================================
# 資料層（不依賴 Tkinter，之後也能直接拿到 Notebook 測試）
# ========================================================
def classify(systolic, diastolic):
    """依分級表判斷；收縮壓、舒張壓取較嚴重的一個"""
    if systolic >= 140 or diastolic >= 90:
        return "高血壓第二期"
    if systolic >= 130 or diastolic >= 80:
        return "高血壓第一期"
    if systolic >= 120:
        return "高血壓前期"
    return "正常"


def parse_date(text):
    """接受 2025-10-01 / 2025/10/1 / 10/1 / 10-1（沒寫年份就用今年）"""
    text = text.strip().replace("/", "-")
    for fmt in ("%Y-%m-%d", "%m-%d"):
        try:
            d = datetime.strptime(text, fmt).date()
            if fmt == "%m-%d":
                d = d.replace(year=date.today().year)
            return d
        except ValueError:
            continue
    raise ValueError("日期格式錯誤，請輸入像 2025-10-01 或 10/1")


def get_conn():
    return sqlite3.connect(DB_PATH)


def init_db():
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS records (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                date      TEXT    NOT NULL,           -- YYYY-MM-DD
                period    TEXT    NOT NULL,           -- AM / PM
                systolic  INTEGER NOT NULL,
                diastolic INTEGER NOT NULL,
                is_demo   INTEGER NOT NULL DEFAULT 0, -- 1 = 示範資料
                UNIQUE (date, period)
            )
            """)


def upsert_record(date_str, period, systolic, diastolic, is_demo=0):
    """新增；同一天同時段已有資料就覆蓋"""
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO records (date, period, systolic, diastolic, is_demo)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(date, period) DO UPDATE SET
                systolic = excluded.systolic,
                diastolic = excluded.diastolic,
                is_demo = excluded.is_demo
            """,
            (date_str, period, systolic, diastolic, is_demo),
        )


def insert_if_absent(date_str, period, systolic, diastolic, is_demo=0):
    """只在該日期、該時段還沒有紀錄時才新增；已有紀錄就跳過。回傳 1 = 新增，0 = 跳過"""
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO records (date, period, systolic, diastolic, is_demo)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(date, period) DO NOTHING
            """,
            (date_str, period, systolic, diastolic, is_demo),
        )
        return cur.rowcount


def delete_records(ids):
    with get_conn() as conn:
        conn.executemany("DELETE FROM records WHERE id = ?", [(i,) for i in ids])


def clear_demo_records():
    with get_conn() as conn:
        return conn.execute("DELETE FROM records WHERE is_demo = 1").rowcount


def load_month(year, month):
    """讀出某月份全部紀錄，回傳 DataFrame（含分級）"""
    prefix = f"{year:04d}-{month:02d}-"
    with get_conn() as conn:
        df = pd.read_sql_query(
            "SELECT id, date, period, systolic, diastolic FROM records "
            "WHERE date LIKE ? ORDER BY date, period",
            conn,
            params=(prefix + "%",),
        )
    df["level"] = [classify(s, d) for s, d in zip(df["systolic"], df["diastolic"])]
    return df


def summarize(df):
    """月統計；沒有資料回傳 None"""
    if df.empty:
        return None
    daily = df.groupby("date")[["systolic", "diastolic"]].mean()
    # 以「當天平均收縮壓」最高者為最高日；相同再比舒張壓
    top_date = daily.sort_values(["systolic", "diastolic"], ascending=False).index[0]
    top_sys, top_dia = daily.loc[top_date]
    by_period = df.groupby("period")[["systolic", "diastolic"]].mean()
    return {
        "count": len(df),
        "days": df["date"].nunique(),
        "avg_sys": df["systolic"].mean(),
        "avg_dia": df["diastolic"].mean(),
        "by_period": by_period,
        "top_date": top_date,
        "top_sys": top_sys,
        "top_dia": top_dia,
        "top_level": classify(round(top_sys), round(top_dia)),
        "level_counts": df["level"].value_counts().to_dict(),
    }


def make_chart(df, year, month, out_path):
    """畫該月折線圖並存成 PNG"""
    fig, ax = plt.subplots(figsize=(8.4, 4.9), dpi=100)
    styles = {
        ("AM", "systolic"): ("早上 收縮壓", "#dc2626", "-", "o"),
        ("AM", "diastolic"): ("早上 舒張壓", "#f97316", "--", "o"),
        ("PM", "systolic"): ("晚上 收縮壓", "#2563eb", "-", "s"),
        ("PM", "diastolic"): ("晚上 舒張壓", "#06b6d4", "--", "s"),
    }
    days_df = df.assign(day=pd.to_datetime(df["date"]).dt.day)
    for (period, col), (label, color, ls, marker) in styles.items():
        sub = days_df[days_df["period"] == period].sort_values("day")
        if not sub.empty:
            ax.plot(
                sub["day"],
                sub[col],
                label=label,
                color=color,
                linestyle=ls,
                marker=marker,
                markersize=4,
                linewidth=1.6,
            )

    # 分級界線：第一期起（收縮壓 130 / 舒張壓 80）、第二期起（收縮壓 140 / 舒張壓 90）
    ax.axhline(
        130, color="#ca8a04", linestyle=":", linewidth=1, label="第一期起 130 / 80"
    )
    ax.axhline(80, color="#ca8a04", linestyle=":", linewidth=1)
    ax.axhline(
        140, color="#b91c1c", linestyle=":", linewidth=1, label="第二期起 140 / 90"
    )
    ax.axhline(90, color="#b91c1c", linestyle=":", linewidth=1)

    # 標出最高日
    info = summarize(df)
    if info:
        top_day = int(info["top_date"][-2:])
        ax.annotate(
            f"最高日 {top_day} 日\n平均 {info['top_sys']:.0f}/{info['top_dia']:.0f}",
            xy=(top_day, info["top_sys"]),
            xytext=(0, 28),
            textcoords="offset points",
            ha="center",
            fontsize=9,
            arrowprops=dict(arrowstyle="->", color="#444"),
        )

    ymin, ymax = ax.get_ylim()
    ax.set_ylim(ymin, ymax + 14)  # 上方留白給「最高日」標註
    ax.set_title(f"{year} 年 {month} 月 血壓變化 (mmHg)", fontsize=13)
    ax.set_xlabel("日期（日）")
    ax.set_ylabel("mmHg")
    ax.set_xlim(0.5, 31.5)
    ax.set_xticks(range(1, 32, 2))
    ax.grid(alpha=0.3)
    ax.legend(loc="upper center", ncol=3, fontsize=8, bbox_to_anchor=(0.5, -0.12))
    fig.tight_layout()
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def make_demo_records(year, month):
    """依月份產生擬真假資料（早上略高、偶爾飆高），標記為示範資料。已有紀錄的日期與時段會跳過，不會覆蓋"""
    first = date(year, month, 1)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    last = min(nxt - timedelta(days=1), date.today())
    d, n = first, 0
    random.seed(year * 100 + month)
    while d <= last:
        for period, base_s, base_d in (("AM", 128, 80), ("PM", 121, 75)):
            sys_ = int(random.gauss(base_s, 6))
            dia = int(random.gauss(base_d, 4))
            if random.random() < 0.07:  # 偶爾一次偏高
                sys_ += random.randint(12, 22)
                dia += random.randint(6, 10)
            n += insert_if_absent(d.isoformat(), period, sys_, dia, is_demo=1)
        d += timedelta(days=1)
    return n


# ========================================================
# 介面層
# ========================================================
class BPApp:
    COLUMNS = ("date", "period", "sys", "dia", "level")
    HEADINGS = ("日期", "時段", "收縮壓", "舒張壓", "判定")

    def __init__(self, root):
        self.root = root
        self.chart_window = None
        root.title("血壓記錄器")
        root.geometry("700x700")
        root.minsize(640, 600)

        today = date.today()
        self.var_date = tk.StringVar(value=today.isoformat())
        self.var_period = tk.StringVar(value="早上")
        self.var_sys = tk.StringVar()
        self.var_dia = tk.StringVar()
        self.var_year = tk.StringVar(value=str(today.year))
        self.var_month = tk.StringVar(value=str(today.month))

        self.build_input_frame()
        self.build_month_frame()
        self.build_table()
        self.build_summary()
        self.refresh()

    # ---------- 版面 ----------
    def build_input_frame(self):
        f = ttk.LabelFrame(self.root, text="新增 / 修改一筆（同一天同時段會覆蓋）")
        f.pack(fill="x", padx=12, pady=(12, 6))

        ttk.Label(f, text="日期").grid(row=0, column=0, padx=6, pady=6)
        ttk.Entry(f, textvariable=self.var_date, width=12).grid(row=0, column=1)

        ttk.Label(f, text="時段").grid(row=0, column=2, padx=6)
        ttk.Combobox(
            f,
            textvariable=self.var_period,
            values=["早上", "晚上"],
            width=6,
            state="readonly",
        ).grid(row=0, column=3)

        ttk.Label(f, text="收縮壓").grid(row=0, column=4, padx=6)
        self.e_sys = ttk.Entry(f, textvariable=self.var_sys, width=6)
        self.e_sys.grid(row=0, column=5)

        ttk.Label(f, text="舒張壓").grid(row=0, column=6, padx=6)
        e_dia = ttk.Entry(f, textvariable=self.var_dia, width=6)
        e_dia.grid(row=0, column=7)

        ttk.Button(f, text="儲存", command=self.on_save).grid(row=0, column=8, padx=10)

        ttk.Label(
            f, text=QUICK_HINT, foreground="#b45309", wraplength=620, justify="left"
        ).grid(row=1, column=0, columnspan=9, padx=6, pady=(0, 6), sticky="w")

        e_dia.bind("<Return>", lambda e: self.on_save())  # 打完按 Enter 就存
        self.e_sys.focus_set()

    def build_month_frame(self):
        f = ttk.Frame(self.root)
        f.pack(fill="x", padx=12, pady=4)

        this_year = date.today().year
        ttk.Label(f, text="檢視月份").pack(side="left")
        cb_y = ttk.Combobox(
            f,
            textvariable=self.var_year,
            width=6,
            state="readonly",
            values=[str(y) for y in range(this_year - 5, this_year + 2)],
        )
        cb_y.pack(side="left", padx=4)
        cb_m = ttk.Combobox(
            f,
            textvariable=self.var_month,
            width=4,
            state="readonly",
            values=[str(m) for m in range(1, 13)],
        )
        cb_m.pack(side="left")
        cb_y.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        cb_m.bind("<<ComboboxSelected>>", lambda e: self.refresh())

        ttk.Button(f, text="折線圖", command=self.open_chart_window).pack(
            side="left", padx=(16, 4)
        )
        ttk.Button(f, text="匯出 CSV", command=self.on_export).pack(side="left", padx=4)
        ttk.Button(f, text="刪除選取", command=self.on_delete).pack(side="left", padx=4)
        ttk.Button(f, text="量測提醒", command=self.show_guide).pack(
            side="left", padx=4
        )

        f2 = ttk.Frame(self.root)
        f2.pack(fill="x", padx=12)
        ttk.Button(f2, text="產生示範資料", command=self.on_demo).pack(side="left")
        ttk.Button(f2, text="清除示範資料", command=self.on_clear_demo).pack(
            side="left", padx=6
        )
        ttk.Label(f2, text="（雙擊表格列可載入到上方修改）", foreground="#6b7280").pack(
            side="left", padx=8
        )

    def build_table(self):
        box = ttk.Frame(self.root)
        box.pack(fill="both", expand=True, padx=12, pady=8)

        self.tree = ttk.Treeview(box, columns=self.COLUMNS, show="headings", height=14)
        widths = (110, 70, 80, 80, 120)
        for col, head, w in zip(self.COLUMNS, self.HEADINGS, widths):
            self.tree.heading(col, text=head)
            self.tree.column(col, width=w, anchor="center")
        for level, color in LEVEL_COLORS.items():
            self.tree.tag_configure(level, background=color)

        sb = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", self.on_row_double_click)

    def build_summary(self):
        self.lbl_summary = ttk.Label(
            self.root, text="", justify="left", font=("", 11), anchor="w"
        )
        self.lbl_summary.pack(fill="x", padx=14, pady=(0, 4))
        self.lbl_status = ttk.Label(self.root, text="", foreground="#16a34a")
        self.lbl_status.pack(fill="x", padx=14, pady=(0, 10))

    # ---------- 量測提醒視窗 ----------
    def show_guide(self):
        win = tk.Toplevel(self.root)
        win.title("量測提醒")
        win.transient(self.root)
        f = ttk.Frame(win, padding=14)
        f.pack()

        ttk.Label(f, text="高血壓分級（根據居家血壓）", font=("", 13, "bold")).pack(
            anchor="w"
        )
        table = ttk.Frame(f)
        table.pack(anchor="w", pady=(6, 0))
        for c, head in enumerate(("血壓分類", "收縮壓 (mmHg)", "舒張壓 (mmHg)")):
            ttk.Label(table, text=head, font=("", 10, "bold"), width=14).grid(
                row=0, column=c, padx=4, pady=2
            )
        for r, (name, s, d) in enumerate(GRADES, 1):
            for c, text in enumerate((name, s, d)):
                tk.Label(table, text=text, width=14, bg=LEVEL_COLORS[name]).grid(
                    row=r, column=c, padx=4, pady=1
                )
        ttk.Label(
            f, text=GRADE_SOURCE, foreground="#6b7280", wraplength=480, justify="left"
        ).pack(anchor="w", pady=(6, 0))

        ttk.Label(f, text="正確測量血壓", font=("", 13, "bold")).pack(
            anchor="w", pady=(14, 0)
        )
        for i, step in enumerate(GUIDE_STEPS, 1):
            ttk.Label(f, text=f"{i}. {step}", wraplength=480, justify="left").pack(
                anchor="w", pady=2
            )

        ttk.Button(f, text="關閉", command=win.destroy).pack(pady=(10, 0))

    # ---------- 事件 ----------
    def current_ym(self):
        return int(self.var_year.get()), int(self.var_month.get())

    def on_save(self):
        try:
            d = parse_date(self.var_date.get())
            sys_ = int(self.var_sys.get())
            dia = int(self.var_dia.get())
        except ValueError as e:
            msg = str(e) if "日期" in str(e) else "收縮壓、舒張壓請輸入整數"
            messagebox.showwarning("輸入錯誤", msg)
            return
        if not (60 <= sys_ <= 260 and 30 <= dia <= 160):
            messagebox.showwarning(
                "輸入錯誤", "數值不合理，請再確認（收縮壓 60~260、舒張壓 30~160）"
            )
            return
        if sys_ <= dia:
            messagebox.showwarning(
                "輸入錯誤", "收縮壓（高壓）應該大於舒張壓（低壓），是不是填反了？"
            )
            return

        period = "AM" if self.var_period.get() == "早上" else "PM"
        upsert_record(d.isoformat(), period, sys_, dia)
        level = classify(sys_, dia)

        # 跳到該筆資料所在的月份
        self.var_year.set(str(d.year))
        self.var_month.set(str(d.month))
        self.var_sys.set("")
        self.var_dia.set("")
        self.refresh()
        self.set_status(
            f"已儲存 {d.isoformat()} {PERIOD_LABEL[period]} {sys_}/{dia} → {level}"
        )
        self.e_sys.focus_set()

    def on_row_double_click(self, _event):
        sel = self.tree.selection()
        if not sel:
            return
        d, period, s, dia, _level = self.tree.item(sel[0], "values")
        self.var_date.set(d)
        self.var_period.set(period)
        self.var_sys.set(s)
        self.var_dia.set(dia)

    def on_delete(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("提示", "請先在表格選取要刪除的紀錄")
            return
        if messagebox.askyesno("確認刪除", f"確定刪除選取的 {len(sel)} 筆紀錄？"):
            delete_records([int(i) for i in sel])  # iid 就是資料庫 id
            self.refresh()
            self.set_status(f"已刪除 {len(sel)} 筆")

    def on_demo(self):
        year, month = self.current_ym()
        n = make_demo_records(year, month)
        self.refresh()
        self.set_status(
            f"已產生 {year}/{month} 示範資料 {n} 筆（可用「清除示範資料」一鍵移除）"
        )

    def on_clear_demo(self):
        if not messagebox.askyesno(
            "確認", "只會刪除「示範資料」，你自己輸入的紀錄不受影響。確定清除嗎？"
        ):
            return
        n = clear_demo_records()
        self.refresh()
        self.set_status(f"已清除示範資料 {n} 筆")

    def on_export(self):
        year, month = self.current_ym()
        df = load_month(year, month)
        if df.empty:
            messagebox.showinfo("提示", "這個月份沒有資料可以匯出")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            initialfile=f"血壓紀錄_{year}-{month:02d}.csv",
            filetypes=[("CSV", "*.csv")],
        )
        if not path:
            return
        out = df.drop(columns="id").assign(period=df["period"].map(PERIOD_LABEL))
        out.columns = ["日期", "時段", "收縮壓", "舒張壓", "判定"]
        out.to_csv(path, index=False, encoding="utf-8-sig")
        self.set_status(f"已匯出 {path}")

    # ---------- 圖表視窗 ----------
    def open_chart_window(self):
        year, month = self.current_ym()
        df = load_month(year, month)
        if df.empty:
            messagebox.showwarning("提示", "這個月份還沒有資料，請先輸入或產生示範資料")
            return
        if self.chart_window is not None and self.chart_window.winfo_exists():
            self.chart_window.destroy()  # 重新開，確保圖是最新的

        png = Path(__file__).parent / f"bp_chart_{year}_{month:02d}.png"
        make_chart(df, year, month, png)

        top = tk.Toplevel(self.root)
        self.chart_window = top
        top.title(f"{year} 年 {month} 月血壓折線圖")
        top.transient(self.root)
        img = tk.PhotoImage(file=str(png))
        lbl = tk.Label(top, image=img)
        lbl.image = img  # 保留參考，避免被回收變空白
        lbl.pack(padx=8, pady=8)

    # ---------- 重新整理 ----------
    def refresh(self):
        year, month = self.current_ym()
        df = load_month(year, month)

        for item in self.tree.get_children():
            self.tree.delete(item)
        for row in df.itertuples():
            self.tree.insert(
                "",
                tk.END,
                iid=str(row.id),
                tags=(row.level,),
                values=(
                    row.date,
                    PERIOD_LABEL[row.period],
                    row.systolic,
                    row.diastolic,
                    row.level,
                ),
            )

        info = summarize(df)
        if info is None:
            self.lbl_summary.config(text=f"{year} 年 {month} 月：目前沒有紀錄")
            return
        bp = info["by_period"]
        lines = [
            f"{year} 年 {month} 月：共 {info['count']} 筆（{info['days']} 天有量）"
            f"　整月平均 {info['avg_sys']:.0f}/{info['avg_dia']:.0f}",
        ]
        if "AM" in bp.index and "PM" in bp.index:
            lines.append(
                f"早上平均 {bp.loc['AM', 'systolic']:.0f}/{bp.loc['AM', 'diastolic']:.0f}"
                f"　晚上平均 {bp.loc['PM', 'systolic']:.0f}/{bp.loc['PM', 'diastolic']:.0f}"
            )
        lines.append(
            f"血壓最高的一天：{info['top_date']}"
            f"（當天平均 {info['top_sys']:.0f}/{info['top_dia']:.0f}，{info['top_level']}）"
        )
        counts = "　".join(f"{k} {info['level_counts'].get(k, 0)}" for k in LEVELS)
        lines.append(f"各等級筆數：{counts}")
        self.lbl_summary.config(text="\n".join(lines))

    def set_status(self, text):
        self.lbl_status.config(text=text)


def main():
    init_db()
    root = tk.Tk()
    BPApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
