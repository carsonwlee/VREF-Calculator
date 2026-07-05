"""Simple tkinter GUI for the VREF Calculator."""
from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from vref_calc import compute_vref
from vref_calc.aircraft_data import ModelResolutionError
from vref_calc.pipeline import VrefResult

PLACEHOLDER = "—"


class VrefGui:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("VREF Calculator")
        self.root.minsize(480, 320)

        self._csv_path = tk.StringVar()
        self._status = tk.StringVar()
        self._model = tk.StringVar(value=PLACEHOLDER)
        self._landing_weight = tk.StringVar(value=PLACEHOLDER)
        self._vref = tk.StringVar(value=PLACEHOLDER)
        self._computing = False

        self._build_ui()
        self._csv_path.trace_add("write", self._on_path_changed)

    def _build_ui(self) -> None:
        pad = {"padx": 12, "pady": 6}
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill=tk.BOTH, expand=True)

        ttk.Label(main, text="VREF Calculator", font=("", 16, "bold")).pack(anchor=tk.W, **pad)

        file_row = ttk.Frame(main)
        file_row.pack(fill=tk.X, **pad)
        ttk.Label(file_row, text="Flight log:").pack(side=tk.LEFT)
        self._path_entry = ttk.Entry(file_row, textvariable=self._csv_path, state="readonly")
        self._path_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 8))
        ttk.Button(file_row, text="Browse…", command=self._on_browse).pack(side=tk.LEFT)

        self._calc_btn = ttk.Button(main, text="Calculate", command=self._on_calculate, state=tk.DISABLED)
        self._calc_btn.pack(anchor=tk.W, **pad)

        results = ttk.LabelFrame(main, text="Results", padding=12)
        results.pack(fill=tk.BOTH, expand=True, **pad)

        ttk.Label(results, text="Aircraft:").grid(row=0, column=0, sticky=tk.W, pady=4)
        ttk.Label(results, textvariable=self._model).grid(row=0, column=1, sticky=tk.W, padx=(12, 0), pady=4)

        ttk.Label(results, text="Landing weight:").grid(row=1, column=0, sticky=tk.W, pady=4)
        ttk.Label(results, textvariable=self._landing_weight, font=("", 14, "bold")).grid(
            row=1, column=1, sticky=tk.W, padx=(12, 0), pady=4
        )

        ttk.Label(results, text="VREF:").grid(row=2, column=0, sticky=tk.W, pady=4)
        ttk.Label(results, textvariable=self._vref, font=("", 14, "bold")).grid(
            row=2, column=1, sticky=tk.W, padx=(12, 0), pady=4
        )

        results.columnconfigure(1, weight=1)

        self._status_label = ttk.Label(main, textvariable=self._status, foreground="red", wraplength=440)
        self._status_label.pack(fill=tk.X, **pad)

        self._warnings_frame = ttk.LabelFrame(main, text="Warnings", padding=8)
        self._warnings_text = tk.Text(
            self._warnings_frame,
            height=4,
            wrap=tk.WORD,
            state=tk.DISABLED,
            relief=tk.FLAT,
            background=self.root.cget("bg"),
        )
        self._warnings_text.pack(fill=tk.BOTH, expand=True)

    def _on_path_changed(self, *_args: object) -> None:
        path = self._csv_path.get().strip()
        if path:
            self._calc_btn.config(state=tk.NORMAL if not self._computing else tk.DISABLED)
            self._reset_results()
        else:
            self._calc_btn.config(state=tk.DISABLED)

    def _reset_results(self) -> None:
        self._model.set(PLACEHOLDER)
        self._landing_weight.set(PLACEHOLDER)
        self._vref.set(PLACEHOLDER)
        self._status.set("")
        self._hide_warnings()

    def _hide_warnings(self) -> None:
        self._warnings_frame.pack_forget()
        self._set_warnings_text("")

    def _set_warnings_text(self, text: str) -> None:
        self._warnings_text.config(state=tk.NORMAL)
        self._warnings_text.delete("1.0", tk.END)
        if text:
            self._warnings_text.insert(tk.END, text)
        self._warnings_text.config(state=tk.DISABLED)

    def _on_browse(self) -> None:
        path = filedialog.askopenfilename(
            title="Select flight log CSV",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if path:
            self._csv_path.set(path)
            self._status.set("")

    def _on_calculate(self) -> None:
        path = self._csv_path.get().strip()
        if not path:
            self._status.set("Please select a flight log CSV.")
            return
        if not Path(path).is_file():
            self._status.set(f"File not found: {path}")
            return

        self._computing = True
        self._calc_btn.config(state=tk.DISABLED)
        self._status.set("Computing…")
        self._status_label.config(foreground="")
        self._hide_warnings()

        thread = threading.Thread(target=self._compute_worker, args=(path,), daemon=True)
        thread.start()

    def _compute_worker(self, path: str) -> None:
        try:
            result = compute_vref(path)
        except ModelResolutionError as exc:
            self.root.after(0, lambda: self._on_compute_error(str(exc)))
        except (FileNotFoundError, ValueError) as exc:
            self.root.after(0, lambda: self._on_compute_error(str(exc)))
        except Exception as exc:
            self.root.after(0, lambda: self._on_compute_error(f"Unexpected error: {exc}"))
        else:
            self.root.after(0, lambda: self._on_compute_success(result))

    def _on_compute_success(self, result: VrefResult) -> None:
        self._model.set(f"{result.model_name} [{result.model_id}]")
        self._landing_weight.set(f"{result.landing_weight_lb:,.0f} lb")
        self._vref.set(f"{result.vref_kias:.0f} KIAS")
        self._status.set("")
        self._status_label.config(foreground="")

        if result.warnings:
            self._set_warnings_text("\n".join(f"• {w}" for w in result.warnings))
            self._warnings_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=6)
        else:
            self._hide_warnings()

        self._computing = False
        self._calc_btn.config(state=tk.NORMAL)

    def _on_compute_error(self, message: str) -> None:
        self._model.set(PLACEHOLDER)
        self._landing_weight.set(PLACEHOLDER)
        self._vref.set(PLACEHOLDER)
        self._status.set(message)
        self._status_label.config(foreground="red")
        self._hide_warnings()
        self._computing = False
        self._calc_btn.config(state=tk.NORMAL)


def main() -> None:
    root = tk.Tk()
    VrefGui(root)
    root.mainloop()


if __name__ == "__main__":
    main()
