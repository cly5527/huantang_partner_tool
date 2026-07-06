"""Tkinter 界面。main.py 只负责启动，不放业务逻辑。"""

from __future__ import annotations

import os
import subprocess
import sys
import tkinter as tk
import webbrowser
from dataclasses import dataclass
from tkinter import messagebox, ttk
from typing import Any, Callable
from app.paths import writable_data_dir

from app.developer_profile import (
    DEVELOPER_APP_ICON_PATH,
    DEVELOPER_NAME,
    DEVELOPER_TAGLINE,
    PROJECT_DESCRIPTION,
    RELEASE_CHANNEL,
    RELEASE_DATE,
    RELEASE_URL,
    RELEASE_VERSION,
    has_developer_app_icon,
)

from app.calculator import (
    available_races,
    build_race_growth,
    confidence_label,
    diagnose_input,
    estimate_quality_multiplier,
    evaluate_observation,
    format_stats,
    infer_patterns,
    normalize_race,
    normalize_quality,
    predict_stats,
    resolve_quality_multipliers,
    result_reference_levels,
    validate_level,
)
from app.constants import (
    APP_TITLE,
    BASE_STATS,
    BUILD_ID,
    PATTERNS,
    QUALITY_LABELS,
    QUALITY_MULTIPLIERS,
    QUALITY_ORDER,
    SEED_OBSERVATIONS,
    STAT_LABELS,
)
from app.name_search import (
    PartnerNameOption,
    build_partner_name_options,
    compact_text,
    display_partner_name,
    option_matches,
    row_matches,
)
from app.repository import (
    allocate_instance_id,
    apply_builtin_overrides,
    BUILTIN_COMPLETABLE_FIELDS,
    catalog_contains_partner,
    custom_catalog_contains_partner,
    delete_custom_partner,
    find_race_supplement_target,
    load_builtin_overrides,
    load_catalog,
    load_custom_catalog,
    load_quality_calibrations,
    instance_ids_for_partner,
    load_user_observations,
    merge_catalog,
    migrate_observations_to_custom_catalog,
    save_builtin_overrides,
    save_custom_catalog,
    save_quality_calibrations,
    save_user_observations,
    update_builtin_partner,
    update_custom_partner,
    upsert_custom_partner,
)


@dataclass(frozen=True)
class NameSuggestion:
    """名称候选只保存纯名称与可确定的种族；界面只显示 name。"""

    name: str
    race: str
    initials: str


class NameAutocomplete(ttk.Frame):
    """普通 Entry + 悬浮候选窗。

    关键设计：名称栏不是 ttk.Combobox；候选窗是独立 Toplevel，绝不 grid/pack
    到表单中，所以出现/消失不会挤动控件，也不会触发 ttk 原生 popdown 的焦点错误。
    候选行是 Label，不用 Listbox，不会留下蓝底白字的“选中行”。
    """

    def __init__(
        self,
        parent: tk.Misc,
        *,
        name_var: tk.StringVar,
        race_var: tk.StringVar,
        provider: Callable[[str], list[NameSuggestion]],
        on_confirm: Callable[[NameSuggestion], None],
        width: int = 25,
    ) -> None:
        super().__init__(parent)
        self.name_var = name_var
        self.race_var = race_var
        self.provider = provider
        self.on_confirm = on_confirm
        self._updating = False
        self._suggestions: list[NameSuggestion] = []
        self._active_index = 0
        self._hide_job: str | None = None
        self._row_widgets: list[tk.Label] = []

        self.entry = ttk.Entry(self, textvariable=self.name_var, width=width)
        self.entry.pack(fill="x")

        root = self.winfo_toplevel()
        # 根窗口会在销毁时先于子控件失效；保存引用可避免销毁回调再次
        # 调用 winfo_toplevel() 时触发 TclError。
        self._root_window = root
        self.popup = tk.Toplevel(root)
        self.popup.withdraw()
        self.popup.overrideredirect(True)
        self.popup.configure(background="#B9DDF5")
        self.popup_frame = tk.Frame(self.popup, background="#FFFFFF", borderwidth=0)
        self.popup_frame.pack(fill="both", expand=True, padx=1, pady=1)

        self.name_var.trace_add("write", self._on_text_changed)
        self.entry.bind("<KeyPress>", self._on_key_press)
        self.entry.bind("<FocusOut>", self._schedule_hide)
        self.entry.bind("<Configure>", self._reposition)
        root.bind("<Configure>", self._reposition, add="+")
        root.bind("<Destroy>", self._dispose_popup, add="+")

    def set_confirmed(self, name: str, race: str) -> None:
        """从查询页带入已确认伙伴：仅写入，不打开候选窗。"""
        self._cancel_hide_job()
        self._updating = True
        try:
            self.name_var.set(display_partner_name(name))
            self.race_var.set(race)
        finally:
            self._updating = False
        self.hide()

    def _on_text_changed(self, *_args: object) -> None:
        if self._updating:
            return
        query = compact_text(self.name_var.get())
        if not query:
            self.race_var.set("未确认")
            self.hide()
            return
        self._suggestions = self.provider(query)[:8]
        self._active_index = 0
        if self._suggestions:
            self._rebuild_popup_rows()
            self.show()
        else:
            # 手动输入时，尚未确认/无匹配的名称不擅自设置种族。
            self.race_var.set("未确认")
            self.hide()

    def _on_key_press(self, event: tk.Event) -> str | None:
        if event.keysym in {"Down", "Up"} and self._suggestions:
            step = 1 if event.keysym == "Down" else -1
            self._active_index = (self._active_index + step) % len(self._suggestions)
            self._paint_active_row()
            return "break"
        if event.keysym == "Return":
            if self._suggestions:
                self._choose(self._active_index)
            else:
                self._confirm_exact_or_unknown()
            return "break"
        if event.keysym == "Escape":
            self.hide()
            return "break"
        return None

    def _confirm_exact_or_unknown(self) -> None:
        raw = display_partner_name(self.name_var.get())
        if not raw:
            self.race_var.set("未确认")
            self.hide()
            return
        all_matches = self.provider(raw)
        exact = [item for item in all_matches if compact_text(item.name) == compact_text(raw)]
        if len(exact) == 1:
            self._choose_suggestion(exact[0])
        else:
            self.race_var.set("未确认")
            self.hide()

    def _rebuild_popup_rows(self) -> None:
        for child in self.popup_frame.winfo_children():
            child.destroy()
        self._row_widgets.clear()
        for index, suggestion in enumerate(self._suggestions):
            # 只显示纯名称。没有地点、种族、首字母、也没有默认蓝色选中状态。
            label = tk.Label(
                self.popup_frame,
                text=suggestion.name,
                anchor="w",
                padx=10,
                pady=5,
                background="#FFFFFF",
                foreground="#173B57",
                font=("Microsoft YaHei UI", 10),
                cursor="hand2",
            )
            label.pack(fill="x")
            label.bind("<ButtonRelease-1>", lambda _event, i=index: self._choose(i))
            label.bind("<Enter>", lambda _event, i=index: self._set_active(i))
            self._row_widgets.append(label)
        # 不主动高亮；只有用户按方向键或鼠标悬停时才给浅灰色反馈。
        self._paint_active_row(show_active=False)

    def _set_active(self, index: int) -> None:
        self._active_index = index
        self._paint_active_row(show_active=True)

    def _paint_active_row(self, *, show_active: bool = True) -> None:
        for index, label in enumerate(self._row_widgets):
            color = "#EAF6FF" if show_active and index == self._active_index else "#FFFFFF"
            try:
                label.configure(background=color)
            except tk.TclError:
                pass

    def _choose(self, index: int) -> None:
        if not self._suggestions:
            return
        index = max(0, min(index, len(self._suggestions) - 1))
        self._choose_suggestion(self._suggestions[index])

    def _choose_suggestion(self, suggestion: NameSuggestion) -> None:
        self._updating = True
        try:
            self.name_var.set(suggestion.name)
        finally:
            self._updating = False
        self.on_confirm(suggestion)
        # 选中后销毁行并隐藏；不会在输入框下残留任何蓝底/白字候选。
        self.hide()
        self.entry.focus_set()
        self.entry.icursor("end")

    def show(self) -> None:
        if not self._suggestions:
            return
        self._position_popup()
        try:
            self.popup.deiconify()
            self.popup.lift()
        except tk.TclError:
            pass

    def _position_popup(self, _event: object | None = None) -> None:
        if not self._suggestions:
            return
        try:
            self.entry.update_idletasks()
            self.popup_frame.update_idletasks()
            width = max(self.entry.winfo_width(), 200)
            height = min(len(self._suggestions), 6) * 31 + 2
            x = self.entry.winfo_rootx()
            y = self.entry.winfo_rooty() + self.entry.winfo_height() + 2
            self.popup.geometry(f"{width}x{height}+{x}+{y}")
        except tk.TclError:
            pass

    def _reposition(self, _event: object | None = None) -> None:
        try:
            if self.popup.winfo_viewable() and self._suggestions:
                self._position_popup()
        except tk.TclError:
            pass

    def _schedule_hide(self, _event: object | None = None) -> None:
        self._cancel_hide_job()
        # 不读取 focus_get()，不触碰 ttk popdown，完全避开此前 KeyError: popdown。
        self._hide_job = self.after(130, self._hide_after_focus_out)

    def _hide_after_focus_out(self) -> None:
        self._hide_job = None
        self.hide()

    def _cancel_hide_job(self) -> None:
        if self._hide_job is not None:
            try:
                self.after_cancel(self._hide_job)
            except tk.TclError:
                pass
            self._hide_job = None

    def hide(self) -> None:
        self._cancel_hide_job()
        self._suggestions = []
        self._active_index = 0
        for child in self.popup_frame.winfo_children():
            child.destroy()
        self._row_widgets.clear()
        try:
            self.popup.withdraw()
        except tk.TclError:
            pass

    def _dispose_popup(self, event: tk.Event) -> None:
        # 根窗口销毁时，子 Frame 的 Tcl 路径可能已经失效，不能再调用
        # self.winfo_toplevel()；使用初始化时保存的根窗口引用。
        if event.widget is not self._root_window:
            return
        try:
            self.popup.destroy()
        except tk.TclError:
            pass


def _apply_developer_window_icon(window: tk.Misc) -> None:
    """加载开发者固定的 ICO 到 Windows 标题栏和任务栏。

    运行 .py 时使用 assets/favicon.ico；文件缺失或当前平台不支持时静默回退，
    不影响程序启动。最终打包为 EXE 时，仍应在打包工具中单独指定该 ICO。
    """
    if not has_developer_app_icon():
        return
    try:
        # iconbitmap 对 Windows .ico 最稳定；default 参数也会影响后续顶层窗口。
        window.iconbitmap(default=str(DEVELOPER_APP_ICON_PATH))
    except (tk.TclError, OSError):
        pass


class HoverTip:
    """稳定的悬浮说明气泡：用于“个体ID”旁的轻量问号标识。

    旧实现只依赖 <Enter> 事件并在 80 ms 后隐藏。在 Windows / ttk 混合控件中，
    问号标识附近的鼠标移动偶尔会先触发 <Leave>，导致 show 回调被取消，从而看起来
    “完全不提示”。新版同时监听 Enter、Motion，并延长离开后的隐藏缓冲；气泡始终置顶。
    """

    def __init__(self, widget: tk.Widget, text: str, *, delay_ms: int = 220) -> None:
        self.widget = widget
        self.text = text
        self.delay_ms = delay_ms
        self.popup: tk.Toplevel | None = None
        self._show_job: str | None = None
        self._hide_job: str | None = None
        self._pointer_inside = False
        self._destroyed = False

        # 同时监听 Enter 和 Motion。某些 Windows 环境下，紧凑 Label 的 Enter
        # 事件可能被相邻 ttk 控件吞掉；Motion 能保证指针停留时仍会触发说明。
        widget.bind("<Enter>", self._on_enter, add="+")
        widget.bind("<Motion>", self._on_motion, add="+")
        widget.bind("<Leave>", self._on_leave, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")
        widget.bind("<Destroy>", self._dispose, add="+")

    def _on_enter(self, _event: object | None = None) -> None:
        self._pointer_inside = True
        self._cancel_hide()
        self._schedule_show()

    def _on_motion(self, _event: object | None = None) -> None:
        self._pointer_inside = True
        self._cancel_hide()
        if self.popup is None:
            self._schedule_show()

    def _on_leave(self, _event: object | None = None) -> None:
        self._pointer_inside = False
        self._cancel_show()
        # 给 Windows 的 Enter/Leave 抖动留出缓冲；不会在问号上刚停住就消失。
        try:
            self._hide_job = self.widget.after(260, self._hide_if_outside)
        except tk.TclError:
            self._hide_job = None

    def _schedule_show(self) -> None:
        if self._destroyed or self.popup is not None or self._show_job is not None:
            return
        try:
            self._show_job = self.widget.after(self.delay_ms, self.show)
        except tk.TclError:
            self._show_job = None

    def _hide_if_outside(self) -> None:
        self._hide_job = None
        if not self._pointer_inside:
            self._hide()

    def _cancel_show(self) -> None:
        if self._show_job is not None:
            try:
                self.widget.after_cancel(self._show_job)
            except tk.TclError:
                pass
            self._show_job = None

    def _cancel_hide(self) -> None:
        if self._hide_job is not None:
            try:
                self.widget.after_cancel(self._hide_job)
            except tk.TclError:
                pass
            self._hide_job = None

    def show(self) -> None:
        self._show_job = None
        if self._destroyed or self.popup is not None or not self._pointer_inside:
            return
        try:
            if not self.widget.winfo_exists():
                return
            root = self.widget.winfo_toplevel()
            popup = tk.Toplevel(root)
            popup.withdraw()
            popup.overrideredirect(True)
            popup.configure(background="#77BCE4", takefocus=0)
            try:
                # 防止无边框窗体被主窗口或其他控件遮住，Windows 下尤其重要。
                popup.attributes("-topmost", True)
            except tk.TclError:
                pass

            body = tk.Frame(popup, background="#F7FCFF", padx=10, pady=8)
            body.pack(fill="both", expand=True, padx=1, pady=1)
            tk.Label(
                body,
                text=self.text,
                justify="left",
                anchor="w",
                wraplength=340,
                background="#F7FCFF",
                foreground="#173B52",
                font=("Microsoft YaHei UI", 9),
            ).pack(anchor="w")
            popup.update_idletasks()
            width = popup.winfo_reqwidth()
            height = popup.winfo_reqheight()

            # 默认显示在问号正下方，避免覆盖问号本身；屏幕边缘再自动翻转。
            x = self.widget.winfo_rootx() - 4
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 7
            screen_w = popup.winfo_screenwidth()
            screen_h = popup.winfo_screenheight()
            if x + width > screen_w - 8:
                x = max(8, screen_w - width - 8)
            if y + height > screen_h - 8:
                y = max(8, self.widget.winfo_rooty() - height - 7)
            popup.geometry(f"+{x}+{y}")
            popup.deiconify()
            popup.lift()
            self.popup = popup
        except tk.TclError:
            self._hide()

    def _hide(self, _event: object | None = None) -> None:
        self._hide_job = None
        self._cancel_show()
        popup, self.popup = self.popup, None
        if popup is not None:
            try:
                popup.destroy()
            except tk.TclError:
                pass

    def _dispose(self, _event: object | None = None) -> None:
        self._destroyed = True
        self._pointer_inside = False
        self._cancel_show()
        self._cancel_hide()
        self._hide()


class PartnerAssistantApp(ttk.Frame):
    def __init__(self, master: tk.Tk) -> None:
        super().__init__(master, padding=12)
        self.master = master
        # 1366×768（以及笔记本常见的高 DPI 缩放）属于紧凑窗口：
        # 减少固定高度控件，并让主要页面具备整页滚动，避免底部按钮/结果被裁掉。
        self.compact_layout = (
            master.winfo_screenheight() <= 850
            or master.winfo_screenwidth() <= 1200
        )
        self._tab_padding = 7 if self.compact_layout else 10
        self._lookup_detail_lines = 10 if self.compact_layout else 18
        # 小屏幕优先保证“结果记录”标题与至少三条结果可见：
        # 候选区适度压缩，结果表本身通过内部滚动条承载更多行。
        self._candidate_rows = 2 if self.compact_layout else 3
        self._prediction_rows_visible = 3 if self.compact_layout else 5
        self._observation_rows_visible = 10
        # 原始底库为 2024-07-12 整理；可通过 builtin_overrides.json 本地补全/修正，
        # 不会直接覆盖 catalog.json。后续新伙伴写入 custom_catalog.json。
        self.base_builtin_catalog = load_catalog()
        self.builtin_overrides = load_builtin_overrides()
        self.builtin_catalog = apply_builtin_overrides(self.base_builtin_catalog, self.builtin_overrides)
        self.user_observations = load_user_observations()
        # 紫、橙、蓝、绿均为已验证固定倍率；历史本地校准文件不会覆盖固定口径。
        self.quality_calibrations = load_quality_calibrations()
        self.quality_multipliers = resolve_quality_multipliers(self.quality_calibrations)
        self.custom_catalog = load_custom_catalog()
        self.custom_catalog, migrated = migrate_observations_to_custom_catalog(
            builtin_catalog=self.base_builtin_catalog,
            custom_rows=self.custom_catalog,
            observations=self.user_observations,
        )
        if migrated:
            save_custom_catalog(self.custom_catalog)
        self.catalog = merge_catalog(self.builtin_catalog, self.custom_catalog)
        self.races = available_races(self.catalog)
        self.race_choices = [*self.races, "未确认"]
        self.all_observations = [*SEED_OBSERVATIONS, *self.user_observations]
        self.name_options: list[PartnerNameOption] = []
        self._rebuild_name_options()
        self._lookup_rows: list[dict[str, Any]] = []
        # 记录表的每一行都映射回真实数据，供“载入 / 删除”使用。
        # key: Treeview iid；value: (来源, 原始下标, 数据行)。
        self._record_item_map: dict[str, tuple[str, int, dict[str, Any]]] = {}
        self._auto_job: str | None = None

        self.pack(fill="both", expand=True)
        self._setup_style()
        self._build_ui()

    def _setup_style(self) -> None:
        """浅蓝主题：背景与交互强调使用浅蓝，所有信息文字保持深色高对比。"""
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        self.colors = {
            "page": "#F7FBFF", "surface": "#FFFFFF", "text": "#1F2937", "strong": "#172B3A",
            "muted": "#5B7080", "border": "#C9E2F2", "accent": "#489FD0", "accent_hover": "#287FAF",
            "accent_soft": "#E8F6FF", "header": "#DDF2FF", "header_badge": "#C7E9FA",
        }
        c = self.colors
        page, surface, text, muted, border = c["page"], c["surface"], c["text"], c["muted"], c["border"]
        accent, accent_hover = c["accent"], c["accent_hover"]
        self.master.configure(background=page)
        self.configure(style="App.TFrame")
        style.configure("App.TFrame", background=page)
        style.configure("Tab.TFrame", background=page)
        style.configure("Surface.TFrame", background=surface)
        style.configure("TFrame", background=page)
        style.configure("TLabel", background=page, foreground=text, font=("Microsoft YaHei UI", 10))
        style.configure("Header.TLabel", background=page, foreground=c["strong"], font=("Microsoft YaHei UI", 16, "bold"))
        style.configure("Section.TLabel", background=page, foreground=c["strong"], font=("Microsoft YaHei UI", 11, "bold"))
        style.configure("Hint.TLabel", background=page, foreground=muted, font=("Microsoft YaHei UI", 9))
        style.configure("Locked.TLabel", background="#F1F7FA", foreground="#657785", font=("Microsoft YaHei UI", 10), padding=(7, 5))
        style.configure("Warn.TLabel", background=page, foreground="#A95412", font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("Good.TLabel", background=page, foreground="#147A52", font=("Microsoft YaHei UI", 10, "bold"))
        # 误差分级：淡黄 = 允许范围；黄 = 建议复核；红 = 差额较大。
        style.configure("Allowed.TLabel", background="#FFF9E8", foreground="#806000", font=("Microsoft YaHei UI", 10, "bold"), padding=(8, 4))
        style.configure("Attention.TLabel", background="#FFF0C2", foreground="#805A00", font=("Microsoft YaHei UI", 10, "bold"), padding=(8, 4))
        style.configure("Caution.TLabel", background=page, foreground="#966900", font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("Error.TLabel", background=page, foreground="#B42318", font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("RequiredError.TLabel", background=page, foreground="#B42318", font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("StrongError.TLabel", background="#FFF1F1", foreground="#B42318", font=("Microsoft YaHei UI", 11, "bold"), padding=(8, 5))
        style.configure("StrongWarn.TLabel", background="#FFF8E6", foreground="#8A6500", font=("Microsoft YaHei UI", 10, "bold"), padding=(8, 5))
        button_padding = (9, 3) if self.compact_layout else (10, 5)
        primary_padding = (11, 3) if self.compact_layout else (12, 5)
        notebook_padding = (12, 6) if self.compact_layout else (16, 8)
        tree_rowheight = 25 if self.compact_layout else 28
        style.configure("TButton", background=surface, foreground="#263B4A", bordercolor=border, lightcolor=surface, darkcolor=border, padding=button_padding, font=("Microsoft YaHei UI", 10))
        style.map("TButton", background=[("active", c["accent_soft"]), ("pressed", "#D7EEFA"), ("disabled", "#F2F7FA")], foreground=[("disabled", "#8DA1AE")], bordercolor=[("focus", accent)])
        style.configure("Primary.TButton", background=accent, foreground="#FFFFFF", bordercolor=accent, lightcolor=accent, darkcolor=accent, padding=primary_padding, font=("Microsoft YaHei UI", 10, "bold"))
        style.map("Primary.TButton", background=[("active", accent_hover), ("pressed", "#1D6C96"), ("disabled", "#B8DFF3")], foreground=[("disabled", "#FFFFFF")])
        style.configure("Danger.TButton", background="#FFF4F5", foreground="#B4233C", bordercolor="#FFD0D8", lightcolor="#FFF4F5", darkcolor="#FFD0D8", padding=(10, 5))
        style.map("Danger.TButton", background=[("active", "#FFE8EC"), ("pressed", "#FFD7DF")], foreground=[("disabled", "#F29AAE")])
        # 紧凑问号按钮：替代会挤出窗口的长段静态提示文字。
        style.configure("Info.TButton", background="#EAF6FF", foreground="#156A97", bordercolor="#A9D9F2", lightcolor="#EAF6FF", darkcolor="#A9D9F2", padding=(5, 4), font=("Microsoft YaHei UI", 10, "bold"))
        style.map("Info.TButton", background=[("active", "#D9F0FC"), ("pressed", "#C5E7F8")])
        style.configure("TEntry", fieldbackground=surface, foreground=text, bordercolor=border, lightcolor=surface, darkcolor=border, padding=(6, 4))
        style.map("TEntry", bordercolor=[("focus", accent)], lightcolor=[("focus", "#BEE4F8")])
        style.configure("Invalid.TEntry", fieldbackground="#FFF2F2", foreground="#8B1E1E", bordercolor="#D92D20", lightcolor="#FFF2F2", darkcolor="#D92D20", padding=(6, 4))
        style.map("Invalid.TEntry", bordercolor=[("focus", "#B42318")])
        style.configure("TCombobox", fieldbackground=surface, background=surface, foreground=text, bordercolor=border, lightcolor=surface, darkcolor=border, arrowsize=13, padding=(5, 3))
        style.map("TCombobox", fieldbackground=[("readonly", surface)], selectbackground=[("readonly", c["accent_soft"])], selectforeground=[("readonly", text)], bordercolor=[("focus", accent)])
        style.configure("Invalid.TCombobox", fieldbackground="#FFF2F2", background="#FFF2F2", foreground="#8B1E1E", bordercolor="#D92D20", lightcolor="#FFF2F2", darkcolor="#D92D20", arrowsize=13, padding=(5, 3))
        style.map("Invalid.TCombobox", fieldbackground=[("readonly", "#FFF2F2")], bordercolor=[("focus", "#B42318")])
        style.configure("TCheckbutton", background=page, foreground=text, font=("Microsoft YaHei UI", 10))
        style.configure("TLabelframe", background=surface, bordercolor=border, lightcolor=surface, darkcolor=border, relief="solid", borderwidth=1)
        style.configure("TLabelframe.Label", background=page, foreground="#263B4A", font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("TNotebook", background=page, borderwidth=0, tabmargins=(0, 0, 0, 0))
        style.configure("TNotebook.Tab", background="#EAF6FD", foreground="#334A5B", borderwidth=0, padding=notebook_padding, font=("Microsoft YaHei UI", 10, "bold"))
        style.map("TNotebook.Tab", background=[("selected", surface), ("active", "#E0F2FC")], foreground=[("selected", "#155B82"), ("active", "#155B82")])
        style.configure("TPanedwindow", background=page, sashwidth=5, sashrelief="flat")
        style.configure("Treeview", background=surface, fieldbackground=surface, foreground=text, bordercolor=border, rowheight=tree_rowheight, font=("Microsoft YaHei UI", 10))
        style.map("Treeview", background=[("selected", "#DDF2FF")], foreground=[("selected", "#173B57")])
        style.configure("Treeview.Heading", background="#EEF8FE", foreground="#344E60", relief="flat", font=("Microsoft YaHei UI", 9, "bold"), padding=(7, 6))
        style.map("Treeview.Heading", background=[("active", "#DCEFF9")])
        style.configure("Vertical.TScrollbar", background="#BFDFF0", troughcolor=page, arrowcolor="#5B7080", bordercolor=page)

    def _center_dialog_in_main_window(self, dialog: tk.Toplevel) -> None:
        """把编辑弹窗按主程序窗口中心定位，并限制在当前屏幕内。"""
        self.master.update_idletasks()
        dialog.update_idletasks()

        parent_x = self.master.winfo_rootx()
        parent_y = self.master.winfo_rooty()
        parent_width = max(self.master.winfo_width(), self.master.winfo_reqwidth())
        parent_height = max(self.master.winfo_height(), self.master.winfo_reqheight())
        dialog_width = max(dialog.winfo_reqwidth(), dialog.winfo_width())
        dialog_height = max(dialog.winfo_reqheight(), dialog.winfo_height())

        x = parent_x + (parent_width - dialog_width) // 2
        y = parent_y + (parent_height - dialog_height) // 2

        screen_width = dialog.winfo_screenwidth()
        screen_height = dialog.winfo_screenheight()
        x = max(0, min(x, max(0, screen_width - dialog_width)))
        y = max(0, min(y, max(0, screen_height - dialog_height)))
        dialog.geometry(f"{dialog_width}x{dialog_height}+{x}+{y}")

    def _rebuild_name_options(self) -> None:
        """名称联想直接读取“内置图鉴 + 本地扩展图鉴”。

        保存过的图鉴外伙伴会进入 custom_catalog.json，因此它们既会被名称联想提示，
        也会出现在“伙伴图鉴”列表里；不再只是孤立的一条实测记录。
        """
        self.name_options = build_partner_name_options(self.catalog.get("partners", []))

    def _is_builtin_partner(self, name: object) -> bool:
        """只有内置底库命中时才锁定保存；自建扩展图鉴可以持续追加实测。"""
        return catalog_contains_partner(self.base_builtin_catalog, name)

    def _is_custom_partner(self, name: object) -> bool:
        return custom_catalog_contains_partner(self.custom_catalog, name)

    def _refresh_merged_catalog(self) -> None:
        self.builtin_catalog = apply_builtin_overrides(self.base_builtin_catalog, self.builtin_overrides)
        self.catalog = merge_catalog(self.builtin_catalog, self.custom_catalog)
        self._rebuild_name_options()
        self._update_header_summary()
        if hasattr(self, "lookup_category_box"):
            categories = sorted({str(row.get("category", "")) for row in self.catalog.get("partners", []) if row.get("category")})
            self.lookup_category_box.configure(values=["全部", *categories])
        self._update_calc_save_state()
        self._update_obs_save_state()

    def _ensure_custom_catalog_partner(self, name: object, race: object) -> bool:
        """确保图鉴外伙伴已进入本地扩展图鉴，返回本次是否新建图鉴条目。"""
        self.custom_catalog, created, changed = upsert_custom_partner(
            self.custom_catalog,
            name=name,
            race=race,
        )
        if changed:
            save_custom_catalog(self.custom_catalog)
            self._refresh_merged_catalog()
        return created

    def _update_header_summary(self) -> None:
        """刷新标题区的图鉴数量徽标。"""
        if not hasattr(self, "header_builtin_var"):
            return
        builtin_count = sum(1 for row in self.catalog.get("partners", []) if row.get("source") != "custom")
        custom_count = sum(1 for row in self.catalog.get("partners", []) if row.get("source") == "custom")
        self.header_builtin_var.set(f"内置 {builtin_count}")
        self.header_custom_var.set(f"扩展 {custom_count}")

    def _show_toast(self, message: str, *, kind: str = "success") -> None:
        """显示不会打断操作的悬浮提示。

        提示窗为独立 Toplevel，不占用“实测记录”选项卡的垂直空间；
        保存后自动淡出式关闭，避免 messagebox 让用户额外确认。
        """
        old_toast = getattr(self, "_toast_window", None)
        if old_toast is not None:
            try:
                old_toast.destroy()
            except tk.TclError:
                pass
        old_job = getattr(self, "_toast_job", None)
        if old_job is not None:
            try:
                self.after_cancel(old_job)
            except tk.TclError:
                pass

        palette = {
            "success": ("#E9F8F1", "#177A52", "#A7DFC6"),
            "info": ("#EEF8FE", "#1E719F", "#B9DDF5"),
            "warning": ("#FFF9E8", "#8A6500", "#F0D797"),
        }
        background, foreground, border = palette.get(kind, palette["info"])
        toast = tk.Toplevel(self.master)
        self._toast_window = toast
        toast.withdraw()
        toast.overrideredirect(True)
        toast.transient(self.master)
        toast.configure(background=border)
        shell = tk.Frame(toast, background=background, padx=13, pady=9)
        shell.pack(fill="both", expand=True, padx=1, pady=1)
        tk.Label(
            shell, text=message, background=background, foreground=foreground,
            font=("Microsoft YaHei UI", 9, "bold"), justify="left", anchor="w",
            wraplength=350,
        ).pack()
        toast.update_idletasks()
        self.master.update_idletasks()
        x = self.master.winfo_rootx() + self.master.winfo_width() - toast.winfo_reqwidth() - 22
        y = self.master.winfo_rooty() + 72
        x = max(0, x)
        y = max(0, y)
        toast.geometry(f"+{x}+{y}")
        try:
            toast.deiconify()
            toast.lift()
        except tk.TclError:
            return

        def close_toast() -> None:
            try:
                toast.destroy()
            except tk.TclError:
                pass
            if getattr(self, "_toast_window", None) is toast:
                self._toast_window = None
            self._toast_job = None

        self._toast_job = self.after(2600, close_toast)

    def _build_ui(self) -> None:
        c = self.colors
        header = tk.Frame(self, background=c["header"], highlightthickness=0)
        header.pack(fill="x", pady=(0, 6 if self.compact_layout else 9))
        header_body = tk.Frame(header, background=c["header"])
        header_body.pack(
            fill="x",
            padx=12 if self.compact_layout else 16,
            pady=(7, 6) if self.compact_layout else (11, 10),
        )

        # 页头不再读取 developer_logo.png。品牌识别仅保留窗口/任务栏 favicon.ico；
        # 此处用浅蓝色细竖线与文字层级维持简洁的应用标题区。
        brand = tk.Frame(header_body, background=c["header"])
        brand.pack(side="left", fill="x", expand=True)
        tk.Frame(brand, background=c["accent"], width=4, height=38).pack(side="left", padx=(0, 10), pady=1)
        brand_text = tk.Frame(brand, background=c["header"])
        brand_text.pack(side="left", fill="x", expand=True)
        tk.Label(
            brand_text, text=APP_TITLE, background=c["header"], foreground=c["strong"],
            font=("Microsoft YaHei UI", 15 if self.compact_layout else 17, "bold"), anchor="w",
        ).pack(anchor="w")
        tk.Label(
            brand_text, text=DEVELOPER_TAGLINE, background=c["header"], foreground="#4B6475",
            font=("Microsoft YaHei UI", 9), anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        summary = tk.Frame(header_body, background=c["header"])
        summary.pack(side="right", anchor="e")
        self.header_builtin_var = tk.StringVar()
        self.header_custom_var = tk.StringVar()

        def badge(parent: tk.Misc, variable: tk.StringVar, background: str, foreground: str = "#223C4E") -> None:
            shell = tk.Frame(parent, background=background, padx=8, pady=4)
            shell.pack(side="left", padx=(6, 0))
            tk.Label(shell, textvariable=variable, background=background, foreground=foreground,
                     font=("Microsoft YaHei UI", 9, "bold")).pack()

        badge(summary, self.header_builtin_var, c["header_badge"])
        badge(summary, self.header_custom_var, "#D5EFFB")
        badge(summary, tk.StringVar(value=RELEASE_VERSION), c["accent"], "#FFFFFF")
        accent_line = tk.Frame(header, background="#82C8EA", height=3)
        accent_line.pack(fill="x", side="bottom")
        self._update_header_summary()

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        # 业务页面不使用整页 Canvas 滚动：
        # 1080p 及以上屏幕不应出现“页面级”滚动条；小屏靠紧凑布局保证关键区可见。
        # 各表格只在自己的数据超过可见行数时显示内部滚动条。
        self.lookup_tab = ttk.Frame(self.notebook, padding=self._tab_padding, style="Tab.TFrame")
        self.calc_tab = ttk.Frame(self.notebook, padding=self._tab_padding, style="Tab.TFrame")
        self.obs_tab = ttk.Frame(self.notebook, padding=self._tab_padding, style="Tab.TFrame")
        self.lookup_body = self.lookup_tab
        self.calc_body = self.calc_tab
        self.obs_body = self.obs_tab
        self.rules_tab = ttk.Frame(self.notebook, padding=0, style="Tab.TFrame")
        self.notebook.add(self.lookup_tab, text="伙伴图鉴")
        self.notebook.add(self.calc_tab, text="成长推算")
        self.notebook.add(self.obs_tab, text="实测记录")
        self.notebook.add(self.rules_tab, text="使用说明")

        self._build_lookup_tab()
        self._build_calc_tab()
        self._build_obs_tab()
        self._build_rules_tab()
        self._build_menu_bar()

    def _build_menu_bar(self) -> None:
        """建立轻量桌面菜单：文件操作与开发者/版本信息统一放到帮助菜单。"""
        menu_bar = tk.Menu(self.master, tearoff=False)

        file_menu = tk.Menu(menu_bar, tearoff=False)
        file_menu.add_command(label="打开数据目录", command=self._open_data_directory)
        file_menu.add_separator()
        file_menu.add_command(label="退出", command=self.master.destroy)
        menu_bar.add_cascade(label="文件", menu=file_menu)

        help_menu = tk.Menu(menu_bar, tearoff=False)
        help_menu.add_command(label="使用说明", command=self._show_usage)
        help_menu.add_separator()
        # 版本、发布地址、开发者署名统一收纳在“关于本软件”中，菜单保持简洁。
        help_menu.add_command(label="关于本软件", command=self._show_about_dialog)
        menu_bar.add_cascade(label="帮助", menu=help_menu)
        self.master.configure(menu=menu_bar)

    def _show_usage(self) -> None:
        self.notebook.select(self.rules_tab)

    def _open_data_directory(self) -> None:
        data_dir = writable_data_dir()
        data_dir.mkdir(parents=True, exist_ok=True)
        try:
            if hasattr(os, "startfile"):
                os.startfile(str(data_dir))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(data_dir)])
            else:
                subprocess.Popen(["xdg-open", str(data_dir)])
        except OSError as exc:
            messagebox.showerror(APP_TITLE, f"无法打开数据目录：{exc}", parent=self.master)

    def _open_release_page(self) -> None:
        url = RELEASE_URL.strip()
        if not url:
            messagebox.showinfo(
                APP_TITLE,
                "尚未配置发布地址。\n\n开发者可在 app/developer_profile.py 中填写 RELEASE_URL。",
                parent=self.master,
            )
            return
        try:
            webbrowser.open_new_tab(url)
        except OSError as exc:
            messagebox.showerror(APP_TITLE, f"无法打开发布地址：{exc}", parent=self.master)

    def _show_about_dialog(self) -> None:
        dialog = tk.Toplevel(self.master)
        dialog.title("关于本软件")
        _apply_developer_window_icon(dialog)
        dialog.transient(self.master)
        dialog.resizable(False, False)
        outer = ttk.Frame(dialog, padding=18, style="Tab.TFrame")
        outer.pack(fill="both", expand=True)

        title = ttk.Label(outer, text=APP_TITLE, style="Section.TLabel")
        title.grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(outer, text=PROJECT_DESCRIPTION, style="Hint.TLabel", wraplength=420).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(5, 14)
        )

        info = (
            ("开发者", DEVELOPER_NAME),
            ("版本", RELEASE_VERSION),
            ("发布日期", RELEASE_DATE),
            ("发行渠道", RELEASE_CHANNEL),
            ("发布地址", RELEASE_URL.strip() or "未配置"),
        )
        for row, (label, value) in enumerate(info, start=2):
            ttk.Label(outer, text=f"{label}：", style="Hint.TLabel").grid(row=row, column=0, sticky="nw", pady=3)
            ttk.Label(outer, text=value, style="TLabel", wraplength=360).grid(row=row, column=1, sticky="w", pady=3)

        ttk.Label(
            outer,
            text="开发者可通过 app/developer_profile.py 配置本页信息；程序仅使用 assets/favicon.ico 作为窗口与任务栏图标。",
            style="Hint.TLabel",
            wraplength=420,
        ).grid(row=7, column=0, columnspan=2, sticky="w", pady=(14, 12))
        buttons = ttk.Frame(outer)
        buttons.grid(row=8, column=0, columnspan=2, sticky="e")
        release_state = "normal" if RELEASE_URL.strip() else "disabled"
        ttk.Button(buttons, text="打开发布页", command=self._open_release_page, state=release_state).pack(side="right")
        ttk.Button(buttons, text="关闭", command=dialog.destroy, style="Primary.TButton").pack(side="right", padx=(0, 8))

        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
        self._center_dialog_in_main_window(dialog)
        dialog.deiconify()
        dialog.grab_set()
        dialog.wait_visibility()
        dialog.focus_set()

    # --------- 通用名称联想 ---------

    def _name_suggestions(self, query: str) -> list[NameSuggestion]:
        key = compact_text(query)
        options = [row for row in self.name_options if option_matches(row, key)]
        if key:
            def order(row: PartnerNameOption) -> tuple[int, str, str]:
                pure = compact_text(row.name)
                initials = (compact_text(row.initials), *(compact_text(value) for value in row.extra_initials))
                return (0 if pure.startswith(key) or any(value.startswith(key) for value in initials) else 1, row.name, row.race)
            options.sort(key=order)

        groups: dict[str, list[PartnerNameOption]] = {}
        for row in options:
            groups.setdefault(row.name, []).append(row)
        result: list[NameSuggestion] = []
        for name, rows in groups.items():
            races = {normalize_race(row.race) for row in rows if normalize_race(row.race)}
            race = next(iter(races)) if len(races) == 1 else "未确认"
            result.append(NameSuggestion(name=name, race=race, initials=rows[0].initials))
        return result

    def _make_name_field(self, parent: tk.Misc, name_var: tk.StringVar, race_var: tk.StringVar, width: int = 25) -> NameAutocomplete:
        def confirm(item: NameSuggestion) -> None:
            race_var.set(item.race if item.race in self.races else "未确认")
        return NameAutocomplete(parent, name_var=name_var, race_var=race_var, provider=self._name_suggestions, on_confirm=confirm, width=width)

    @staticmethod
    def _field(parent: tk.Misc, row: int, col: int, label: str, widget: tk.Widget) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=col, sticky="w", padx=(0, 4), pady=4)
        widget.grid(row=row, column=col + 1, sticky="w", padx=(0, 14), pady=4)

    # 个体 ID 用于区分同名但不是同一只的小伙伴。
    # 规则：同一只跨等级/进化时复用同一个 ID；另一只则选择“新建”，
    # 自动生成“名称拼音首字母 + 顺序”，例如 鬼磷火 → GLH-03。
    _NEW_INSTANCE = "新建（"

    def _new_instance_choice(self, name: object) -> str:
        pure_name = display_partner_name(name)
        if not pure_name:
            return "新建（请先填写名称）"
        next_id = allocate_instance_id(self.all_observations, name=pure_name)
        return f"新建（{next_id}）"

    def _is_new_instance_choice(self, value: object) -> bool:
        text = str(value or "").strip()
        # 同时兼容 v2.8 曾保存/显示过的旧文案。
        return text.startswith(self._NEW_INSTANCE) or text == "新建个体（自动编号）"

    def _refresh_instance_selector(
        self, name_var: tk.StringVar, instance_var: tk.StringVar, instance_box: ttk.Combobox, *, keep_current: bool = False
    ) -> None:
        name = display_partner_name(name_var.get())
        existing = instance_ids_for_partner(self.all_observations, name) if name else []
        new_choice = self._new_instance_choice(name)
        values = [new_choice, *existing]
        current = str(instance_var.get() or "").strip()
        try:
            instance_box.configure(values=values)
        except tk.TclError:
            return
        if keep_current and current in existing:
            instance_var.set(current)
        else:
            instance_var.set(new_choice)

    def _select_new_instance(
        self, name_var: tk.StringVar, instance_var: tk.StringVar, instance_box: ttk.Combobox
    ) -> None:
        self._refresh_instance_selector(name_var, instance_var, instance_box)
        instance_var.set(self._new_instance_choice(name_var.get()))

    def _instance_help_marker(self, parent: tk.Misc) -> tk.Label:
        """放在“个体ID”旁的非按钮式悬浮说明标记。"""
        marker = tk.Label(
            parent,
            text="?",
            width=2,
            padx=2,
            pady=1,
            background="#E8F5FD",
            foreground="#1C6F9F",
            font=("Microsoft YaHei UI", 9, "bold"),
            cursor="question_arrow",
            relief="flat",
        )
        tip = HoverTip(
            marker,
            "个体 ID 用于区分同名但不是同一只的小伙伴。\n\n"
            "输入名称后，下拉框会列出已有 ID，并默认显示下一只的自动编号。\n"
            "同一只伙伴升级、进化或更换品质时，选择原 ID；另一只同名伙伴保留“新建（…）”即可。\n"
            "系统会自动生成“拼音首字母 + 顺序”的编号，例如：鬼磷火可记为 GLH-01、GLH-02。\n\n"
            "双击历史实测记录回填时，会自动带回原个体 ID。",
        )
        # 保留引用，避免 Tooltip 在部分 Tk 环境中被提前回收。
        marker._hover_tip = tip  # type: ignore[attr-defined]
        return marker

    def _bind_instance_selector(self, name_var: tk.StringVar, instance_var: tk.StringVar, instance_box: ttk.Combobox) -> None:
        def refresh(*_args: object) -> None:
            self._refresh_instance_selector(name_var, instance_var, instance_box)
        name_var.trace_add("write", refresh)
        self._refresh_instance_selector(name_var, instance_var, instance_box)

    def _resolve_instance_id(self, name: str, requested: str) -> tuple[str, bool]:
        requested = str(requested or "").strip()
        existing = set(instance_ids_for_partner(self.all_observations, name))
        if requested and not self._is_new_instance_choice(requested) and requested in existing:
            return requested, False
        return allocate_instance_id(self.all_observations, name=name), True

    @staticmethod
    def _write_text(widget: tk.Text, text: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text)
        widget.configure(state="disabled")

    # --------- 图鉴查询 ---------
    def _build_lookup_tab(self) -> None:
        filters = ttk.LabelFrame(self.lookup_body, text="筛选", padding=6 if self.compact_layout else 8)
        filters.pack(fill="x")
        self.lookup_keyword = tk.StringVar()
        self.lookup_race = tk.StringVar(value="全部")
        self.lookup_category = tk.StringVar(value="全部")
        self.lookup_source = tk.StringVar(value="全部")
        self.lookup_rare = tk.BooleanVar(value=False)
        self.lookup_count = tk.StringVar(value="")

        ttk.Label(filters, text="名称 / 首字母 / 场景 / 序号：").grid(row=0, column=0, sticky="w")
        ttk.Entry(filters, textvariable=self.lookup_keyword, width=29).grid(row=0, column=1, sticky="w", padx=(0, 12))
        ttk.Label(filters, text="种族：").grid(row=0, column=2, sticky="w")
        ttk.Combobox(filters, textvariable=self.lookup_race, values=["全部", *self.races], state="readonly", width=8).grid(row=0, column=3, sticky="w", padx=(0, 12))
        ttk.Label(filters, text="获取：").grid(row=0, column=4, sticky="w")
        categories = sorted({str(row.get("category", "")) for row in self.catalog.get("partners", []) if row.get("category")})
        self.lookup_category_box = ttk.Combobox(filters, textvariable=self.lookup_category, values=["全部", *categories], state="readonly", width=14)
        self.lookup_category_box.grid(row=0, column=5, sticky="w", padx=(0, 12))

        ttk.Label(filters, text="来源：").grid(row=1, column=0, sticky="w", pady=(7, 0))
        self.lookup_source_box = ttk.Combobox(
            filters,
            textvariable=self.lookup_source,
            values=["全部", "内置", "用户扩展"],
            state="readonly",
            width=12,
        )
        self.lookup_source_box.grid(row=1, column=1, sticky="w", padx=(0, 12), pady=(7, 0))
        ttk.Checkbutton(filters, text="稀有", variable=self.lookup_rare, command=self._render_lookup).grid(row=1, column=2, sticky="w", pady=(7, 0))
        ttk.Button(filters, text="清空", command=self._reset_lookup).grid(row=1, column=3, sticky="w", padx=(12, 0), pady=(7, 0))
        ttk.Label(filters, textvariable=self.lookup_count, style="Hint.TLabel").grid(row=1, column=4, columnspan=2, sticky="w", padx=(18, 0), pady=(7, 0))
        for var in (self.lookup_keyword, self.lookup_race, self.lookup_category, self.lookup_source):
            var.trace_add("write", lambda *_args: self._render_lookup())

        pane = ttk.Panedwindow(self.lookup_body, orient="horizontal")
        pane.pack(fill="both", expand=True, pady=(10, 0))
        left = ttk.Frame(pane, style="Surface.TFrame", padding=6)
        right = ttk.Frame(pane, style="Surface.TFrame", padding=(16, 14, 16, 14))
        pane.add(left, weight=4)
        pane.add(right, weight=2)

        columns = ("source", "name", "id", "scene", "race", "level", "category", "rare")
        self.lookup_tree = ttk.Treeview(left, columns=columns, show="headings", selectmode="browse")
        header = {
            "source": "来源", "name": "小伙伴", "id": "序号", "scene": "场景",
            "race": "种族", "level": "推荐等级", "category": "获取类别", "rare": "稀有",
        }
        widths = {"source": 72, "name": 105, "id": 46, "scene": 112, "race": 45, "level": 68, "category": 95, "rare": 45}
        for col in columns:
            self.lookup_tree.heading(col, text=header[col])
            self.lookup_tree.column(col, width=widths[col], anchor="center" if col not in {"name", "scene", "category"} else "w")
        scrollbar = ttk.Scrollbar(left, orient="vertical", command=self.lookup_tree.yview)
        self.lookup_tree.configure(yscrollcommand=scrollbar.set)
        self.lookup_tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.lookup_tree.tag_configure("rare", foreground="#C14646")
        # 用户扩展条目不只是蓝字：整行使用淡蓝底色，并在“来源”列明确标出“用户扩展”。
        self.lookup_tree.tag_configure("custom", foreground="#1E719F", background="#E6F5FE")
        self.lookup_tree.tag_configure("rare_custom", foreground="#C14646", background="#FFF2F2")
        self.lookup_tree.bind("<<TreeviewSelect>>", self._show_lookup_detail)
        self.lookup_tree.bind("<Double-1>", self._on_lookup_double_click)

        ttk.Label(right, text="基础信息", style="Section.TLabel").pack(anchor="w")
        self.lookup_detail = tk.Text(
            right, height=self._lookup_detail_lines, width=40, wrap="word", font=("Microsoft YaHei UI", 10),
            background="#FFFFFF", foreground="#334E60", relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground="#CFE8F6", highlightcolor="#489FD0",
        )
        # 详情区占用右栏的可变空间；下方“推算/修改/删除”按钮始终保留可见。
        self.lookup_detail.pack(fill="both", expand=True, pady=(6, 8))
        self.lookup_detail.configure(state="disabled")
        actions = ttk.Frame(right)
        actions.pack(anchor="w")
        ttk.Button(actions, text="推算", command=self._bring_selected_to_calc, style="Primary.TButton").pack(side="left")
        self.lookup_edit_button = ttk.Button(actions, text="修改", command=self._edit_selected_partner, state="disabled")
        self.lookup_edit_button.pack(side="left", padx=(7, 0))
        self.lookup_delete_button = ttk.Button(actions, text="删除", command=self._delete_selected_custom_partner, state="disabled", style="Danger.TButton")
        self.lookup_delete_button.pack(side="left", padx=(7, 0))
        ttk.Label(
            right,
            text="双击图鉴记录可查看或补充基础资料；“推算”按钮可将当前伙伴带入成长推算。用户扩展以淡蓝底色显示，可修改或删除。",
            style="Hint.TLabel",
            wraplength=300,
        ).pack(anchor="w", pady=(10, 0))
        ttk.Label(right, text="可在筛选区按来源只看内置或用户扩展；红字伙伴已标记为稀有。", style="Hint.TLabel", wraplength=300).pack(anchor="w", pady=(5, 0))
        self._render_lookup()

    def _reset_lookup(self) -> None:
        self.lookup_keyword.set("")
        self.lookup_race.set("全部")
        self.lookup_category.set("全部")
        self.lookup_source.set("全部")
        self.lookup_rare.set(False)

    def _filtered_rows(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        keyword = self.lookup_keyword.get()
        for row in self.catalog.get("partners", []):
            race = normalize_race(row.get("race", ""))
            if keyword and not row_matches(row, keyword):
                continue
            if self.lookup_race.get() != "全部" and race != self.lookup_race.get():
                continue
            if self.lookup_category.get() != "全部" and str(row.get("category", "")) != self.lookup_category.get():
                continue
            source = "用户扩展" if row.get("source") == "custom" else "内置"
            if self.lookup_source.get() != "全部" and source != self.lookup_source.get():
                continue
            if self.lookup_rare.get() and not row.get("mark"):
                continue
            result.append(row)
        return result

    def _render_lookup(self) -> None:
        self.lookup_tree.delete(*self.lookup_tree.get_children())
        self._lookup_rows = self._filtered_rows()
        builtin_count = sum(1 for row in self.catalog.get("partners", []) if row.get("source") != "custom")
        custom_count = sum(1 for row in self.catalog.get("partners", []) if row.get("source") == "custom")
        self.lookup_count.set(
            f"内置 {builtin_count} ｜ 用户扩展 {custom_count} ｜ 当前 {len(self._lookup_rows)}"
        )
        for index, row in enumerate(self._lookup_rows):
            rare = bool(row.get("mark"))
            is_custom = row.get("source") == "custom"
            if is_custom and rare:
                tags: tuple[str, ...] = ("rare_custom",)
            elif is_custom:
                tags = ("custom",)
            elif rare:
                tags = ("rare",)
            else:
                tags = ()
            self.lookup_tree.insert("", "end", iid=str(index), values=(
                "用户扩展" if is_custom else "内置",
                display_partner_name(row.get("name", "")), row.get("id", ""), row.get("scene", ""),
                normalize_race(row.get("race", "")), row.get("level", ""), row.get("category", ""),
                "稀有" if rare else "—",
            ), tags=tags)
        self._write_text(
            self.lookup_detail,
            "从左侧选择伙伴，可查看信息并继续操作。\n双击任意图鉴记录：修改基础资料；点击“推算”：带入成长推算。",
        )
        if hasattr(self, "lookup_edit_button"):
            self.lookup_edit_button.configure(state="disabled")
        if hasattr(self, "lookup_delete_button"):
            self.lookup_delete_button.configure(state="disabled")

    def _show_lookup_detail(self, _event: object | None = None) -> None:
        selected = self.lookup_tree.selection()
        if not selected:
            return
        row = self._lookup_rows[int(selected[0])]
        race = normalize_race(row.get("race", ""))
        mechanic = next((item for item in self.catalog.get("raceMechanics", []) if normalize_race(item.get("race", "")) == race), None)
        source_text = "用户扩展" if row.get("source") == "custom" else "内置"
        lines = [
            f"名称：{display_partner_name(row.get('name', ''))}",
            f"来源：{source_text}",
            f"序号：{row.get('id', '') or '—'}",
            f"场景：{row.get('scene', '') or '—'}",
            f"种族：{race if race != '未确认' else '未确认'}",
            f"推荐等级：{row.get('level', '') or '—'}",
            f"获取：{row.get('category', '') or '—'}",
        ]
        if row.get("mark"):
            lines.append("稀有：是")
        if row.get("source") == "custom":
            from app.name_search import pinyin_initials
            initials = str(row.get("initials", "")).strip() or pinyin_initials(display_partner_name(row.get("name", "")))
            lines.append(f"首字母：{initials}")
        if row.get("note"):
            lines.append(f"备注：{row['note']}")
        if mechanic:
            lines += ["", f"种族特点：{mechanic.get('trait', '')}", f"承伤关系：{mechanic.get('def33', '')} / {mechanic.get('def50', '')}", f"技能关系：{mechanic.get('skill50', '')} / {mechanic.get('skill33', '')}"]
        self._write_text(self.lookup_detail, "\n".join(lines))
        is_custom = row.get("source") == "custom"
        if hasattr(self, "lookup_edit_button"):
            self.lookup_edit_button.configure(state="normal")
        if hasattr(self, "lookup_delete_button"):
            self.lookup_delete_button.configure(state="normal" if is_custom else "disabled")

    def _delete_selected_custom_partner(self) -> None:
        """删除用户扩展图鉴，并让用户决定是否同步删除其全部实测记录。"""
        selected = self.lookup_tree.selection()
        if not selected:
            messagebox.showinfo(APP_TITLE, "请先在伙伴图鉴中选中一只伙伴。")
            return
        row = self._lookup_rows[int(selected[0])]
        if row.get("source") != "custom":
            messagebox.showinfo(APP_TITLE, "内置图鉴可以补充或修正资料，但不能删除；只有“用户扩展”伙伴可以删除。")
            return

        name = display_partner_name(row.get("name", ""))
        linked_count = sum(
            1
            for item in self.user_observations
            if compact_text(display_partner_name(item.get("name", ""))) == compact_text(name)
        )
        choice = messagebox.askyesnocancel(
            APP_TITLE,
            (
                f"删除用户扩展伙伴“{name}”吗？\n\n"
                f"该伙伴当前关联 {linked_count} 条实测记录。\n"
                "选择“是”：图鉴和这些实测记录一起删除。\n"
                "选择“否”：只从伙伴图鉴移除，实测记录继续保留。\n"
                "选择“取消”：不做任何修改。"
            ),
            icon="warning",
        )
        if choice is None:
            return
        try:
            self.custom_catalog, removed = delete_custom_partner(self.custom_catalog, name=name)
        except ValueError as exc:
            messagebox.showwarning(APP_TITLE, str(exc))
            return
        if not removed:
            messagebox.showinfo(APP_TITLE, "未找到该用户扩展伙伴，列表可能已经刷新。")
            return

        save_custom_catalog(self.custom_catalog)
        removed_observations = 0
        if choice:
            before = len(self.user_observations)
            self.user_observations = [
                item
                for item in self.user_observations
                if compact_text(display_partner_name(item.get("name", ""))) != compact_text(name)
            ]
            removed_observations = before - len(self.user_observations)
        else:
            # 保留实测但打上“已移出图鉴”标记，防止启动时的旧版本迁移逻辑
            # 把这只伙伴又自动加回扩展图鉴。
            for item in self.user_observations:
                if compact_text(display_partner_name(item.get("name", ""))) == compact_text(name):
                    item["catalog_deleted"] = True
        self.all_observations = [*SEED_OBSERVATIONS, *self.user_observations]
        save_user_observations(self.user_observations)

        self._refresh_merged_catalog()
        self._render_lookup()
        self._render_obs()
        if choice:
            messagebox.showinfo(APP_TITLE, f"已删除“{name}”的用户扩展图鉴及 {removed_observations} 条实测记录。")
        else:
            messagebox.showinfo(APP_TITLE, f"已从伙伴图鉴移除“{name}”；关联实测记录仍保留在“实测记录”中。")

    def _base_builtin_partner(self, name: object) -> dict[str, Any]:
        """返回原始 catalog.json 中的内置条目，用于判断哪些字段本来为空。"""
        target = compact_text(display_partner_name(name))
        for row in self.base_builtin_catalog.get("partners", []):
            if compact_text(display_partner_name(row.get("name", ""))) == target:
                return dict(row)
        return {}

    def _edit_selected_partner(self) -> None:
        """编辑图鉴条目的基础资料。

        用户扩展可完整编辑；内置伙伴只开放原始 catalog.json 中本来为空的字段，
        并将补充写入 data/builtin_overrides.json，不直接改动原始底库。
        """
        selected = self.lookup_tree.selection()
        if not selected:
            messagebox.showinfo(APP_TITLE, "请先在伙伴图鉴中选中一只伙伴。")
            return
        row = self._lookup_rows[int(selected[0])]
        is_custom = row.get("source") == "custom"
        name = display_partner_name(row.get("name", ""))
        base_row = {} if is_custom else self._base_builtin_partner(name)
        # 只依据原始底库判断，不受本地补充后的当前显示值影响。
        editable_builtin_fields = {
            field for field in BUILTIN_COMPLETABLE_FIELDS
            if not str(base_row.get(field, "") or "").strip()
        }

        dialog = tk.Toplevel(self.master)
        dialog.withdraw()
        dialog.title(f"修改伙伴资料｜{name}")
        _apply_developer_window_icon(dialog)
        dialog.transient(self.master)
        dialog.resizable(False, False)
        outer = ttk.Frame(dialog, padding=14)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="修改伙伴资料", style="Header.TLabel").grid(row=0, column=0, columnspan=4, sticky="w")
        if is_custom:
            description = "用户扩展：可修改全部基础资料，名称为稳定键，此处不改名称。"
        elif editable_builtin_fields:
            readable = "、".join({"id": "序号", "scene": "场景", "race": "种族", "level": "推荐等级", "category": "获取类别", "note": "备注"}[key] for key in BUILTIN_COMPLETABLE_FIELDS if key in editable_builtin_fields)
            description = f"内置图鉴：只可补充底库原本为空的字段（{readable}）；其余资料为内置底库，已锁定。"
        else:
            description = "内置图鉴：该条目的基础资料已完整，底库字段全部锁定，无需修改。"
        ttk.Label(outer, text=description, style="Hint.TLabel", wraplength=560).grid(row=1, column=0, columnspan=4, sticky="w", pady=(4, 12))

        edit_id = tk.StringVar(value=str(row.get("id", "")))
        edit_scene = tk.StringVar(value=str(row.get("scene", "")))
        edit_race = tk.StringVar(value=str(row.get("race", "")).strip())
        edit_level = tk.StringVar(value=str(row.get("level", "")))
        edit_category = tk.StringVar(value=str(row.get("category", "")))
        edit_rare = tk.BooleanVar(value=bool(row.get("mark")))

        def is_editable(field: str) -> bool:
            return is_custom or field in editable_builtin_fields

        def locked_value(parent: tk.Misc, value: object, *, width: int = 14) -> ttk.Label:
            text = str(value or "—")
            label = ttk.Label(parent, text=text, style="Locked.TLabel", width=width, anchor="w")
            return label

        def entry_or_locked(field: str, variable: tk.StringVar, row_no: int, col: int, *, width: int = 14) -> None:
            if is_editable(field):
                ttk.Entry(outer, textvariable=variable, width=width).grid(row=row_no, column=col, sticky="w", padx=(0, 14), pady=4)
            else:
                locked_value(outer, variable.get(), width=width).grid(row=row_no, column=col, sticky="w", padx=(0, 14), pady=4)

        def combo_or_locked(field: str, variable: tk.StringVar, row_no: int, col: int, *, values: list[str], width: int) -> None:
            if is_editable(field):
                ttk.Combobox(outer, textvariable=variable, values=values, state="readonly", width=width).grid(row=row_no, column=col, sticky="w", pady=4)
            else:
                locked_value(outer, variable.get(), width=width).grid(row=row_no, column=col, sticky="w", pady=4)

        ttk.Label(outer, text="名称：").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Label(outer, text=name).grid(row=2, column=1, columnspan=3, sticky="w", pady=4)
        ttk.Label(outer, text="序号：").grid(row=3, column=0, sticky="w", pady=4)
        entry_or_locked("id", edit_id, 3, 1)
        ttk.Label(outer, text="推荐等级：").grid(row=3, column=2, sticky="w", pady=4)
        entry_or_locked("level", edit_level, 3, 3)
        ttk.Label(outer, text="场景：").grid(row=4, column=0, sticky="w", pady=4)
        entry_or_locked("scene", edit_scene, 4, 1, width=26)
        ttk.Label(outer, text="种族：").grid(row=4, column=2, sticky="w", pady=4)
        combo_or_locked("race", edit_race, 4, 3, values=["", *self.races, "未确认"], width=12)
        ttk.Label(outer, text="获取类别：").grid(row=5, column=0, sticky="w", pady=4)
        existing_categories = sorted({str(item.get("category", "")) for item in self.catalog.get("partners", []) if item.get("category")})
        if is_editable("category"):
            ttk.Combobox(outer, textvariable=edit_category, values=["", *existing_categories], width=26).grid(row=5, column=1, columnspan=3, sticky="w", padx=(0, 14), pady=4)
        else:
            locked_value(outer, edit_category.get(), width=42).grid(row=5, column=1, columnspan=3, sticky="w", padx=(0, 14), pady=4)

        if is_custom:
            ttk.Checkbutton(outer, text="稀有伙伴", variable=edit_rare).grid(row=6, column=0, columnspan=2, sticky="w", pady=4)
        else:
            rare_text = "是（内置判定）" if edit_rare.get() else "否（内置判定）"
            ttk.Label(outer, text=f"稀有：{rare_text}", style="Locked.TLabel").grid(row=6, column=0, columnspan=2, sticky="w", pady=4)

        ttk.Label(outer, text="备注：").grid(row=7, column=0, sticky="nw", pady=(6, 4))
        edit_note: tk.Text | None = None
        if is_editable("note"):
            edit_note = tk.Text(outer, width=50, height=4, wrap="word", font=("Microsoft YaHei UI", 10), background="#FFFFFF", foreground="#334E60", relief="flat", borderwidth=0, highlightthickness=1, highlightbackground="#CFE4F3", highlightcolor="#5E8EAC")
            edit_note.grid(row=7, column=1, columnspan=3, sticky="we", pady=(6, 4))
            edit_note.insert("1.0", str(row.get("note", "")))
        else:
            locked_note = ttk.Label(outer, text=str(row.get("note", "") or "—"), style="Locked.TLabel", wraplength=430, justify="left", anchor="nw")
            locked_note.grid(row=7, column=1, columnspan=3, sticky="we", pady=(6, 4))

        status = ttk.Label(outer, text="", style="Hint.TLabel", wraplength=560)
        status.grid(row=8, column=0, columnspan=4, sticky="w", pady=(6, 0))

        def save_changes() -> None:
            try:
                note_value = edit_note.get("1.0", "end-1c") if edit_note is not None else str(row.get("note", ""))
                kwargs = dict(
                    name=name,
                    partner_id=edit_id.get(),
                    scene=edit_scene.get(),
                    race=edit_race.get(),
                    level=edit_level.get(),
                    category=edit_category.get(),
                    mark=edit_rare.get(),
                    note=note_value,
                )
                if is_custom:
                    self.custom_catalog, changed = update_custom_partner(self.custom_catalog, **kwargs)
                    if changed:
                        save_custom_catalog(self.custom_catalog)
                else:
                    self.builtin_overrides, changed = update_builtin_partner(
                        self.builtin_overrides,
                        editable_fields=editable_builtin_fields,
                        **kwargs,
                    )
                    if changed:
                        save_builtin_overrides(self.builtin_overrides)
            except (ValueError, KeyError) as exc:
                messagebox.showwarning(APP_TITLE, str(exc), parent=dialog)
                return
            if not changed:
                status.configure(text="没有可保存的修改。")
                return
            self._refresh_merged_catalog()
            self._render_lookup()
            for iid, candidate in enumerate(self._lookup_rows):
                if compact_text(display_partner_name(candidate.get("name", ""))) == compact_text(name):
                    self.lookup_tree.selection_set(str(iid)); self.lookup_tree.focus(str(iid)); self.lookup_tree.see(str(iid)); self._show_lookup_detail(); break
            self._show_toast(f"已保存“{name}”的基础资料。")
            dialog.after(240, dialog.destroy)

        buttons = ttk.Frame(outer)
        buttons.grid(row=9, column=0, columnspan=4, sticky="e", pady=(12, 0))
        ttk.Button(buttons, text="关闭", command=dialog.destroy).pack(side="right")
        save_state = "normal" if is_custom or editable_builtin_fields else "disabled"
        ttk.Button(buttons, text="保存修改", command=save_changes, style="Primary.TButton", state=save_state).pack(side="right", padx=(0, 8))
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
        self._center_dialog_in_main_window(dialog)
        dialog.deiconify(); dialog.grab_set(); dialog.wait_visibility(); dialog.focus_set()

    def _on_lookup_double_click(self, event: tk.Event) -> str:
        """双击任意图鉴记录均打开基础资料修改窗口。"""
        item_id = self.lookup_tree.identify_row(event.y)
        if not item_id:
            return "break"
        self.lookup_tree.selection_set(item_id)
        self.lookup_tree.focus(item_id)
        self._show_lookup_detail()
        self._edit_selected_partner()
        return "break"

    def _bring_selected_to_calc(self) -> None:
        selected = self.lookup_tree.selection()
        if not selected:
            messagebox.showinfo(APP_TITLE, "请先在列表中选中一只小伙伴。")
            return
        row = self._lookup_rows[int(selected[0])]
        name = display_partner_name(row.get("name", ""))
        race = normalize_race(row.get("race", ""))
        self.calc_name_field.set_confirmed(name, race if race in self.races else "未确认")
        self._select_new_instance(self.calc_name, self.calc_instance_id, self.calc_instance_box)
        self.calc_pattern.set("待自动识别")
        self._show_toast(f"已带入：{name}。继续填写等级、气血、攻击、速度。", kind="info")
        self.notebook.select(self.calc_tab)
        # 焦点去等级，不回到名称框，避免已确认名称被误认为仍在联想选择中。
        self.after_idle(self.calc_level_entry.focus_set)

    # --------- 推算 ---------
    def _build_calc_tab(self) -> None:
        self.calc_name = tk.StringVar()
        self._calc_name_resetting = False
        self.calc_instance_id = tk.StringVar(value="新建（请先填写名称）")
        self.calc_race = tk.StringVar(value="未确认")
        self.calc_quality = tk.StringVar(value="橙")
        self.calc_level = tk.StringVar(value="25")
        self.calc_hp = tk.StringVar()
        self.calc_atk = tk.StringVar()
        self.calc_spd = tk.StringVar()
        self.calc_pattern = tk.StringVar(value="待自动识别")
        self.calc_target = tk.StringVar(value="紫")
        self.calc_note = tk.StringVar()
        self._race_focus_job: str | None = None
        self._calc_auto_job: str | None = None
        self.calc_required_labels: dict[str, ttk.Label] = {}
        self.calc_required_widgets: dict[str, tk.Widget] = {}

        # 紧凑屏幕把纵向留白压缩在输入面板内部，而不是缩小字体。
        field_pady = 2 if self.compact_layout else 4
        field_gap = 9 if self.compact_layout else 14
        section_padding = 5 if self.compact_layout else 10
        box = ttk.LabelFrame(self.calc_body, text="面板", padding=section_padding)
        box.pack(fill="x")
        self.calc_name_field = self._make_name_field(box, self.calc_name, self.calc_race)
        self._field(box, 0, 0, "名称：", self.calc_name_field)
        self.calc_race_label = ttk.Label(box, text="种族：")
        self.calc_race_label.grid(row=0, column=2, sticky="w", padx=(0, 4), pady=field_pady)
        self.calc_race_box = ttk.Combobox(box, textvariable=self.calc_race, values=self.race_choices, state="readonly", width=8)
        self.calc_race_box.grid(row=0, column=3, sticky="w", padx=(0, field_gap), pady=field_pady)
        self.calc_required_labels["race"] = self.calc_race_label
        self.calc_required_widgets["race"] = self.calc_race_box
        self._field(box, 0, 4, "品质：", ttk.Combobox(box, textvariable=self.calc_quality, values=QUALITY_ORDER, state="readonly", width=8))

        self.calc_instance_box = ttk.Combobox(box, textvariable=self.calc_instance_id, values=["新建（请先填写名称）"], state="readonly", width=19)
        calc_id_label = ttk.Frame(box)
        ttk.Label(calc_id_label, text="个体ID：").pack(side="left")
        self._instance_help_marker(calc_id_label).pack(side="left", padx=(4, 0))
        calc_id_label.grid(row=0, column=6, sticky="w", padx=(0, 4), pady=field_pady)
        self.calc_instance_box.grid(row=0, column=7, sticky="w", padx=(0, field_gap), pady=field_pady)

        def req_field(key: str, row: int, col: int, label_text: str, variable: tk.StringVar, width: int = 10) -> ttk.Entry:
            label = ttk.Label(box, text=label_text)
            label.grid(row=row, column=col, sticky="w", padx=(0, 4), pady=field_pady)
            widget = ttk.Entry(box, textvariable=variable, width=width)
            widget.grid(row=row, column=col + 1, sticky="w", padx=(0, field_gap), pady=field_pady)
            self.calc_required_labels[key] = label
            self.calc_required_widgets[key] = widget
            return widget

        self.calc_level_entry = req_field("level", 1, 0, "等级：", self.calc_level)
        req_field("hp", 1, 2, "气血：", self.calc_hp)
        req_field("atk", 1, 4, "攻击：", self.calc_atk)
        req_field("spd", 1, 6, "速度：", self.calc_spd)
        self.calc_pattern_box = ttk.Combobox(box, textvariable=self.calc_pattern, values=["待自动识别", *(p[0] for p in PATTERNS)], state="readonly", width=18)
        self._field(box, 2, 0, "成长：", self.calc_pattern_box)
        self._field(box, 2, 2, "备注：", ttk.Entry(box, textvariable=self.calc_note, width=42))

        actions = ttk.Frame(box)
        actions.grid(row=3, column=0, columnspan=8, sticky="w", pady=((4 if self.compact_layout else 7), 0))
        ttk.Button(actions, text="推算", command=self._calculate, style="Primary.TButton").pack(side="left")
        ttk.Button(actions, text="记录", command=self._open_records).pack(side="left", padx=(7, 0))
        ttk.Button(actions, text="清空", command=self._clear_calc).pack(side="left", padx=7)

        validation = ttk.LabelFrame(self.calc_body, text="输入核验", padding=5 if self.compact_layout else 8)
        validation.pack(fill="x", pady=((5 if self.compact_layout else 8), (4 if self.compact_layout else 6)))
        self.calc_validation_title = ttk.Label(validation, text="等待输入", style="Hint.TLabel")
        self.calc_validation_title.pack(anchor="w")
        self.calc_validation_detail = ttk.Label(
            validation,
            text="填写种族、等级、气血、攻击、速度后，会实时识别成长组合与吻合程度；点击“推算”刷新下方结果并选择是否保存。",
            style="Hint.TLabel", wraplength=1030, justify="left",
        )
        self.calc_validation_detail.pack(anchor="w", pady=((2 if self.compact_layout else 3), 0))

        candidates = ttk.LabelFrame(self.calc_body, text="候选", padding=5 if self.compact_layout else 8)
        candidates.pack(fill="x", pady=(1 if self.compact_layout else 2, 4 if self.compact_layout else 6))
        cols = ("rank", "status", "pattern", "prediction", "difference", "score")
        self.candidate_tree = ttk.Treeview(candidates, columns=cols, show="headings", height=self._candidate_rows)
        for col, text, width in (("rank", "序", 45), ("status", "匹配", 100), ("pattern", "成长", 160), ("prediction", "预计（血/攻/速）", 190), ("difference", "真实－预计", 260), ("score", "误差", 90)):
            self.candidate_tree.heading(col, text=text)
            self.candidate_tree.column(col, width=width, anchor="center")
        self.candidate_tree.tag_configure("exact", foreground="#237A62", background="#EAF8F5")
        self.candidate_tree.tag_configure("allowed", foreground="#806000", background="#FFF9E8")
        self.candidate_tree.tag_configure("attention", foreground="#805A00", background="#FFF0C2")
        self.candidate_tree.tag_configure("warning", foreground="#B33A3A", background="#FFF2F2")
        self.candidate_tree.pack(fill="x")

        # 结果区在小屏幕也固定露出标题和若干行；内容多时只滚动此表。
        prediction = ttk.LabelFrame(self.calc_body, text="结果记录", padding=5 if self.compact_layout else 8)
        prediction.pack(fill="x", pady=(1 if self.compact_layout else 2, 0))
        self.calc_prediction_box = prediction
        result_head = ttk.Frame(prediction)
        result_head.pack(fill="x", pady=(0, 3 if self.compact_layout else 5))
        self.calc_result_hint = ttk.Label(
            result_head,
            text="双击任意结果可回填面板；点击该行末列“保存”即可留档。",
            style="Hint.TLabel",
        )
        self.calc_result_hint.pack(side="left")
        result_cols = ("label", "level", "quality", "hp", "atk", "spd", "note", "action")
        # 结果表固定显示有限行数：小屏至少露出“结果记录”和三条结果；
        # 更多结果由这个表自己的滚动条承载，不再把整个页面继续顶出窗口。
        result_table = ttk.Frame(prediction)
        result_table.pack(fill="x")
        self.pred_tree = ttk.Treeview(
            result_table,
            columns=result_cols,
            show="headings",
            height=self._prediction_rows_visible,
            yscrollcommand=self._sync_prediction_scrollbar,
        )
        self.pred_tree.pack(side="left", fill="x", expand=True)
        self.pred_tree_scrollbar = ttk.Scrollbar(
            result_table,
            orient="vertical",
            command=self.pred_tree.yview,
        )
        for col, text, width, anchor in (
            ("label", "阶段", 118, "w"), ("level", "等级", 62, "center"), ("quality", "品质", 64, "center"),
            ("hp", "气血", 82, "center"), ("atk", "攻击", 72, "center"), ("spd", "速度", 72, "center"),
            ("note", "说明", 280, "w"), ("action", "保存", 78, "center"),
        ):
            self.pred_tree.heading(col, text=text)
            self.pred_tree.column(col, width=width, anchor=anchor, stretch=(col == "note"))
        self.pred_tree.tag_configure("top", background="#F1E8F7", foreground="#54206E")
        self.pred_tree.tag_configure("current", background="#FFF9E8", foreground="#7A5A00")
        self.pred_tree.bind("<ButtonRelease-1>", self._handle_prediction_tree_click, add="+")
        self.pred_tree.bind("<Double-1>", self._apply_prediction_to_calc)
        self.pred_tree.bind("<MouseWheel>", self._scroll_prediction_tree, add="+")
        self._prediction_rows: dict[str, dict[str, Any]] = {}
        self._calc_last_validation_grade: str | None = None
        self._calc_last_fingerprint: tuple[str, ...] | None = None

        # 实时更新成长组合和候选/核验；结果栏只由“推算”显式刷新，避免编辑面板时结果消失。
        for variable in (self.calc_race, self.calc_quality, self.calc_level, self.calc_hp, self.calc_atk, self.calc_spd):
            variable.trace_add("write", self._on_calc_input_changed)
        self.calc_race.trace_add("write", self._clear_calc_race_attention)
        for key, variable in (("race", self.calc_race), ("level", self.calc_level), ("hp", self.calc_hp), ("atk", self.calc_atk), ("spd", self.calc_spd)):
            variable.trace_add("write", lambda *_args, field=key: self._clear_calc_field_error(field))
        self.calc_name.trace_add("write", self._on_calc_name_changed)
        self._bind_instance_selector(self.calc_name, self.calc_instance_id, self.calc_instance_box)
        self._hide_calc_result_save_action()
        self._update_calc_readiness()

    def _sync_prediction_scrollbar(self, first: str, last: str) -> None:
        """仅在结果超过固定可见行数时显示内部纵向滚动条。"""
        scrollbar = getattr(self, "pred_tree_scrollbar", None)
        if scrollbar is None:
            return
        try:
            scrollbar.set(first, last)
            needs_scroll = float(first) > 0.0 or float(last) < 1.0
            if needs_scroll and not scrollbar.winfo_ismapped():
                scrollbar.pack(side="right", fill="y")
            elif not needs_scroll and scrollbar.winfo_ismapped():
                scrollbar.pack_forget()
        except (tk.TclError, ValueError):
            pass

    def _scroll_prediction_tree(self, event: tk.Event) -> str:
        """鼠标位于结果记录上方时，只滚动结果表，而不移动整页。"""
        try:
            if event.delta:
                self.pred_tree.yview_scroll(int(-event.delta / 120), "units")
        except tk.TclError:
            pass
        return "break"

    def _save_state_for_name(self, name: object) -> tuple[str, str]:
        """保存始终服务于实测记录；内置伙伴也允许保存“实测”，只是不会新建图鉴。"""
        pure_name = display_partner_name(name)
        if not pure_name:
            return "disabled", ""
        if self._is_builtin_partner(pure_name):
            return "normal", ""
        if self._is_custom_partner(pure_name):
            return "normal", ""
        return "normal", ""

    def _update_calc_save_state(self, *_args: object) -> None:
        # v3.3 起结果区保留常驻保存入口，并由最新核验结果控制。
        return

    def _update_obs_save_state(self, *_args: object) -> None:
        if hasattr(self, "obs_save_button"):
            state, _hint = self._save_state_for_name(self.obs_name.get())
            self.obs_save_button.configure(state=state)

    def _current_calc_fingerprint(self) -> tuple[str, ...]:
        """用于判断推算结果是否仍对应当前输入，防止改了数字后误点旧结果的保存。"""
        return (
            display_partner_name(self.calc_name.get()),
            normalize_race(self.calc_race.get()),
            normalize_quality(self.calc_quality.get()),
            self.calc_level.get().strip(),
            self.calc_hp.get().strip(),
            self.calc_atk.get().strip(),
            self.calc_spd.get().strip(),
            self.calc_pattern.get().strip(),
        )

    def _hide_calc_result_save_action(self) -> None:
        """重置当前核验状态；结果行自身保留其生成时的保存上下文。"""
        self._calc_last_validation_grade = None
        self._calc_last_fingerprint = None
        if hasattr(self, "calc_result_hint"):
            self.calc_result_hint.configure(
                text="双击任意结果可回填面板；点击该行末列“保存”即可留档。",
                style="Hint.TLabel",
            )
        self._refresh_prediction_action_labels()

    def _mark_calc_result_stale(self) -> None:
        """输入变动时保留上次结果。每行保存使用自己的快照，不会误套到新面板。"""
        if not getattr(self, "_calc_last_fingerprint", None):
            return
        if self._current_calc_fingerprint() == self._calc_last_fingerprint:
            return
        if hasattr(self, "calc_result_hint"):
            self.calc_result_hint.configure(
                text="面板已修改；下方结果保留为上一次推算。结果行仍按其生成时的数据保存。",
                style="Attention.TLabel",
            )

    def _current_calc_record_is_saved(self) -> bool:
        """当前推算面板是否已有完全相同的记录。

        ``all_observations`` 同时包含“实测”和“内测”。因此同一面板若已经
        在任一来源存在，推算页都不再询问“是否保存实测”，避免重复写入或
        把内测样本重复保存为用户实测。
        """
        try:
            name = display_partner_name(self.calc_name.get())
            current_id = str(self.calc_instance_id.get() or "").strip()
            if not name or self._is_new_instance_choice(current_id):
                return False
            row_key = (
                name, current_id, normalize_race(self.calc_race.get()), normalize_quality(self.calc_quality.get()),
                self.calc_pattern.get().strip(), int(self.calc_level.get().strip()),
                int(self.calc_hp.get().strip()), int(self.calc_atk.get().strip()), int(self.calc_spd.get().strip()),
            )
        except (TypeError, ValueError):
            return False
        for row in self.all_observations:
            try:
                other = (
                    display_partner_name(row.get("name", "")), str(row.get("instance_id", "")).strip(),
                    normalize_race(row.get("race", "")), normalize_quality(row.get("quality", "")), str(row.get("pattern", "")).strip(),
                    int(row.get("level", 0) or 0), int(row.get("hp", 0) or 0), int(row.get("atk", 0) or 0), int(row.get("spd", 0) or 0),
                )
            except (TypeError, ValueError):
                continue
            if row_key == other:
                return True
        return False

    def _current_calc_partner_missing_from_catalog(self) -> bool:
        """当前名称是否尚未进入内置或用户扩展图鉴。"""
        name = display_partner_name(self.calc_name.get())
        return bool(name) and not self._is_builtin_partner(name) and not self._is_custom_partner(name)

    def _offer_catalog_race_supplement(self, grade: str) -> bool:
        """在手动推算核验通过后，提示是否用面板种族补全图鉴空值。

        仅补全“种族”这一项，因为当前推算面板只有该项可直接映射到图鉴。
        已有图鉴值永不覆盖；同名多条且无法唯一定位空记录时也不自动猜测。
        """
        if grade not in {"exact", "allowed"}:
            return False
        name = display_partner_name(self.calc_name.get())
        race = normalize_race(self.calc_race.get())
        if not name or race == "未确认":
            return False
        target = find_race_supplement_target(self.catalog, name, race)
        if not target:
            return False

        source = str(target.get("source", "builtin"))
        source_text = "用户扩展图鉴" if source == "custom" else "内置图鉴"
        accepted = messagebox.askyesno(
            APP_TITLE,
            f"“{name}”已收录在{source_text}，但图鉴尚未填写种族。\n\n"
            f"当前面板种族为“{race}”，是否补全到图鉴？\n"
            "仅补充空值，不会覆盖任何已有资料。",
            parent=self.master,
            default="yes",
        )
        if not accepted:
            return False

        try:
            if source == "custom":
                self.custom_catalog, changed = update_custom_partner(
                    self.custom_catalog,
                    name=name,
                    partner_id=target.get("id", ""),
                    scene=target.get("scene", ""),
                    race=race,
                    level=target.get("level", ""),
                    category=target.get("category", ""),
                    mark=bool(target.get("mark")),
                    note=target.get("note", ""),
                    initials=target.get("initials", ""),
                )
                if changed:
                    save_custom_catalog(self.custom_catalog)
            else:
                # 内置图鉴仅允许原始为空字段的本地补充；这里明确只提交 race。
                base_row = self._base_builtin_partner(name)
                if str(base_row.get("race", "") or "").strip():
                    return False
                self.builtin_overrides, changed = update_builtin_partner(
                    self.builtin_overrides,
                    name=name,
                    partner_id=target.get("id", ""),
                    scene=target.get("scene", ""),
                    race=race,
                    level=target.get("level", ""),
                    category=target.get("category", ""),
                    mark=bool(target.get("mark")),
                    note=target.get("note", ""),
                    editable_fields={"race"},
                )
                if changed:
                    save_builtin_overrides(self.builtin_overrides)
        except (ValueError, KeyError) as exc:
            self._show_toast(f"图鉴补全失败：{exc}", kind="warning")
            return False

        if not changed:
            return False
        self._refresh_merged_catalog()
        if hasattr(self, "lookup_tree"):
            self._render_lookup()
        self._show_toast(f"已补全“{name}”的图鉴种族：{race}。")
        return True

    def _add_current_calc_partner_to_catalog(self, *, ask: bool = False) -> bool:
        """只把当前伙伴补入扩展图鉴，不新增实测记录。

        该路径专门用于“面板已在内测/实测中存在，但伙伴尚未收录图鉴”的情形。
        """
        name = display_partner_name(self.calc_name.get())
        if not name or not self._current_calc_partner_missing_from_catalog():
            return False
        if ask:
            accepted = messagebox.askyesno(
                APP_TITLE,
                f"“{name}”暂未收录在伙伴图鉴。\n\n"
                "当前面板已存在相同的内测或实测记录，因此不会再次保存实测。\n"
                "是否将该伙伴加入图鉴？",
                parent=self.master,
                default="yes",
            )
            if not accepted:
                return False
        race = normalize_race(self.calc_race.get())
        self._ensure_custom_catalog_partner(name, race)
        self._set_calc_result_save_action(self._calc_last_validation_grade or "exact")
        self._show_toast(f"已将“{name}”加入用户扩展图鉴。")
        return True

    def _observation_exists(self, row: dict[str, Any]) -> bool:
        """按同一只伙伴、品质、成长、等级与三项面板判断是否已存在完全相同的实测。"""
        try:
            row_key = (
                display_partner_name(row.get("name", "")),
                str(row.get("instance_id", "")).strip(),
                normalize_race(row.get("race", "")),
                normalize_quality(row.get("quality", "")),
                str(row.get("pattern", "")).strip(),
                int(row.get("level", 0) or 0),
                int(row.get("hp", 0) or 0),
                int(row.get("atk", 0) or 0),
                int(row.get("spd", 0) or 0),
            )
        except (TypeError, ValueError):
            return False
        for existing in self.user_observations:
            try:
                existing_key = (
                    display_partner_name(existing.get("name", "")),
                    str(existing.get("instance_id", "")).strip(),
                    normalize_race(existing.get("race", "")),
                    normalize_quality(existing.get("quality", "")),
                    str(existing.get("pattern", "")).strip(),
                    int(existing.get("level", 0) or 0),
                    int(existing.get("hp", 0) or 0),
                    int(existing.get("atk", 0) or 0),
                    int(existing.get("spd", 0) or 0),
                )
            except (TypeError, ValueError):
                continue
            if row_key == existing_key:
                return True
        return False

    def _prediction_row_exists(self, row: dict[str, Any]) -> bool:
        """同一行预测是否已存在于内测或实测，供结果行逐条显示保存状态。"""
        try:
            row_key = (
                display_partner_name(row.get("name", "")), str(row.get("instance_id", "")).strip(),
                normalize_race(row.get("race", "")), normalize_quality(row.get("quality", "")),
                str(row.get("pattern", "")).strip(), int(row.get("level", 0)),
                int(row.get("hp", 0)), int(row.get("atk", 0)), int(row.get("spd", 0)),
            )
        except (TypeError, ValueError):
            return False
        for existing in self.all_observations:
            try:
                existing_key = (
                    display_partner_name(existing.get("name", "")), str(existing.get("instance_id", "")).strip(),
                    normalize_race(existing.get("race", "")), normalize_quality(existing.get("quality", "")),
                    str(existing.get("pattern", "")).strip(), int(existing.get("level", 0) or 0),
                    int(existing.get("hp", 0) or 0), int(existing.get("atk", 0) or 0), int(existing.get("spd", 0) or 0),
                )
            except (TypeError, ValueError):
                continue
            if row_key == existing_key:
                return True
        return False

    def _prediction_action_text(self, payload: dict[str, Any]) -> str:
        """给每一条结果独立决定操作文案，而不是共用全局保存按钮。"""
        if payload.get("grade") not in {"exact", "allowed"}:
            return "待核验"
        name = display_partner_name(payload.get("name", ""))
        if not name:
            return "填写名称"
        instance_id = str(payload.get("instance_id", "")).strip()
        # 只有已确定/已选定的 ID 才能与历史记录查重；“新建”代表另一只同名伙伴。
        if self._is_new_instance_choice(instance_id):
            return "保存"
        row = {
            "name": name, "instance_id": instance_id, "race": payload.get("race", ""),
            "quality": payload.get("quality", ""), "pattern": payload.get("pattern", ""),
            "level": payload.get("level", 0), "hp": payload.get("hp", 0),
            "atk": payload.get("atk", 0), "spd": payload.get("spd", 0),
        }
        if self._prediction_row_exists(row):
            if not self._is_builtin_partner(name) and not self._is_custom_partner(name):
                return "加入图鉴"
            return "已记录"
        return "保存"

    def _refresh_prediction_action_labels(self) -> None:
        if not hasattr(self, "pred_tree"):
            return
        for iid, payload in list(getattr(self, "_prediction_rows", {}).items()):
            if not self.pred_tree.exists(iid):
                continue
            values = list(self.pred_tree.item(iid, "values"))
            if len(values) >= 8:
                values[7] = self._prediction_action_text(payload)
                self.pred_tree.item(iid, values=values)

    def _set_calc_result_save_action(self, grade: str) -> None:
        """保留原方法名兼容调用，但实际改为更新每一条结果的保存状态。"""
        self._calc_last_validation_grade = grade
        self._calc_last_fingerprint = self._current_calc_fingerprint()
        if hasattr(self, "calc_result_hint"):
            if grade == "exact":
                self.calc_result_hint.configure(text="核验高度吻合：每条结果右侧可单独保存。", style="Good.TLabel")
            elif grade == "allowed":
                self.calc_result_hint.configure(text="核验允许范围内：每条结果右侧可单独保存。", style="Allowed.TLabel")
            else:
                self.calc_result_hint.configure(
                    text="当前核验尚未达到保存范围；结果仅供参考。",
                    style="Attention.TLabel" if grade == "attention" else "Error.TLabel",
                )
        self._refresh_prediction_action_labels()

    def _handle_prediction_tree_click(self, event: tk.Event) -> str | None:
        """点击结果行最后一列时，只保存该条结果，不影响其他行。"""
        if self.pred_tree.identify_region(event.x, event.y) != "cell":
            return None
        if self.pred_tree.identify_column(event.x) != "#8":
            return None
        iid = self.pred_tree.identify_row(event.y)
        if not iid or iid not in self._prediction_rows:
            return "break"
        self.pred_tree.selection_set(iid)
        self.pred_tree.focus(iid)
        self._save_prediction_row(iid)
        return "break"

    def _add_prediction_partner_to_catalog(self, payload: dict[str, Any]) -> None:
        name = display_partner_name(payload.get("name", ""))
        if not name or self._is_builtin_partner(name) or self._is_custom_partner(name):
            return
        self._ensure_custom_catalog_partner(name, normalize_race(payload.get("race", "")))
        self._refresh_prediction_action_labels()
        self._show_toast(f"已将“{name}”加入用户扩展图鉴。")

    def _save_prediction_row(self, iid: str) -> None:
        """保存点击的单条结果。保存内容完全取自该行快照，而非当前已被编辑的面板。"""
        payload = self._prediction_rows.get(iid)
        if not payload:
            return
        action = self._prediction_action_text(payload)
        if action == "加入图鉴":
            self._add_prediction_partner_to_catalog(payload)
            return
        if action != "保存":
            return
        name = display_partner_name(payload.get("name", ""))
        if not name:
            self._show_toast("请先填写伙伴名称后再保存结果。", kind="warning")
            return
        try:
            instance_id, created_instance = self._resolve_instance_id(name, str(payload.get("instance_id", "")))
            row = {
                "name": name,
                "instance_id": instance_id,
                "race": normalize_race(payload.get("race", "")),
                "quality": normalize_quality(payload.get("quality", "")),
                "pattern": str(payload.get("pattern", "")).strip(),
                "level": int(payload.get("level", 0)),
                "hp": int(payload.get("hp", 0)),
                "atk": int(payload.get("atk", 0)),
                "spd": int(payload.get("spd", 0)),
                "note": str(payload.get("note", "") or "推算结果留档"),
            }
        except (TypeError, ValueError):
            self._show_toast("该结果行缺少可保存的完整数值。", kind="warning")
            return
        if self._prediction_row_exists(row):
            self._refresh_prediction_action_labels()
            return
        destination = self._choose_save_destination(name)
        if destination == "cancel":
            return
        created_catalog = self._append_user_observation(row, add_to_catalog=(destination == "catalog"))
        # 新建个体的第一条结果确定 ID 后，同次推算的其他结果应继续归到这同一只伙伴。
        original_instance = str(payload.get("instance_id", ""))
        for item in self._prediction_rows.values():
            if (
                display_partner_name(item.get("name", "")) == name
                and str(item.get("instance_id", "")) == original_instance
            ):
                item["instance_id"] = instance_id
        if display_partner_name(self.calc_name.get()) == name:
            self._refresh_instance_selector(self.calc_name, self.calc_instance_id, self.calc_instance_box, keep_current=True)
            self.calc_instance_id.set(instance_id)
        self._refresh_prediction_action_labels()
        details = f"已保存 Lv.{row['level']} {QUALITY_LABELS.get(row['quality'], row['quality'])}｜个体 {instance_id}"
        if created_instance:
            details += "（新建）"
        if created_catalog:
            details += "｜已加入图鉴"
        self._show_toast(details)

    def _update_calc_readiness(self) -> None:
        """提示当前输入状态；信息齐全时会通过防抖实时识别成长与吻合度。"""
        if not hasattr(self, "calc_validation_title"):
            return
        fields = (self.calc_level.get().strip(), self.calc_hp.get().strip(), self.calc_atk.get().strip(), self.calc_spd.get().strip())
        if not all(fields):
            self._clear_calc_validation("需要填写：种族、等级、气血、攻击、速度。填写完整后，会实时识别成长组合与吻合程度。")
            return
        if normalize_race(self.calc_race.get()) == "未确认":
            self.calc_validation_title.configure(text="请补充种族后识别成长", style="Caution.TLabel")
            self.calc_validation_detail.configure(text="基础面板已填写；请选择种族后，程序会自动识别成长组合与差额。", style="Hint.TLabel")
            return
        try:
            validate_level(self.calc_level.get())
            int(self.calc_hp.get().strip()); int(self.calc_atk.get().strip()); int(self.calc_spd.get().strip())
        except ValueError:
            self.calc_validation_title.configure(text="请检查输入格式", style="Caution.TLabel")
            self.calc_validation_detail.configure(text="等级、气血、攻击、速度应为整数；修正后会自动刷新成长识别。", style="Hint.TLabel")
            return
        self.calc_validation_title.configure(text="正在识别成长…", style="Hint.TLabel")
        self.calc_validation_detail.configure(text="面板参数已齐全，正在实时匹配成长组合与核验差额。点击“推算”可刷新结果并保存。", style="Hint.TLabel")

    def _schedule_realtime_identify(self, *_args: object) -> None:
        """输入停止约 220ms 后刷新成长/候选，避免逐字符计算造成卡顿。"""
        job = getattr(self, "_calc_auto_job", None)
        if job:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass
        self._calc_auto_job = self.after(220, self._run_realtime_identify)

    def _run_realtime_identify(self) -> None:
        self._calc_auto_job = None
        if self._validate_calc_inputs(auto=True):
            self._calculate(auto=True)

    def _on_calc_input_changed(self, *_args: object) -> None:
        # 旧结果不清空：输入发生变化时只标记为“待刷新”。
        self._mark_calc_result_stale()
        self._update_calc_readiness()
        self._schedule_realtime_identify()

    def _reset_calc_after_name_cleared(self) -> None:
        if self._calc_name_resetting:
            return
        self._calc_name_resetting = True
        try:
            self.calc_race.set("未确认")
            self.calc_quality.set("橙")
            self.calc_level.set("25")
            self.calc_hp.set("")
            self.calc_atk.set("")
            self.calc_spd.set("")
            self.calc_pattern.set("待自动识别")
            self.calc_target.set("紫")
            self.calc_note.set("")
            job = getattr(self, "_calc_auto_job", None)
            if job:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
                self._calc_auto_job = None
            self._refresh_instance_selector(self.calc_name, self.calc_instance_id, self.calc_instance_box)
            self._hide_calc_result_save_action()
            if hasattr(self, "candidate_tree"):
                self.candidate_tree.delete(*self.candidate_tree.get_children())
            if hasattr(self, "pred_tree"):
                self.pred_tree.delete(*self.pred_tree.get_children())
            self._clear_calc_validation()
        finally:
            self._calc_name_resetting = False

    def _on_calc_name_changed(self, *_args: object) -> None:
        self._update_calc_save_state()
        # 名称变更不清空上一轮结果；仅标记结果需要刷新。完全清空名称才重置面板。
        if not display_partner_name(self.calc_name.get()):
            self._reset_calc_after_name_cleared()
            return
        self._mark_calc_result_stale()

    def _reset_obs_after_name_cleared(self) -> None:
        if getattr(self, "_obs_name_resetting", False):
            return
        self._obs_name_resetting = True
        try:
            self.obs_race.set("未确认")
            self.obs_quality.set("橙")
            self.obs_level.set("25")
            self.obs_hp.set("")
            self.obs_atk.set("")
            self.obs_spd.set("")
            self.obs_pattern.set("自动识别")
            self.obs_note.set("用户新增实测")
            self._refresh_instance_selector(self.obs_name, self.obs_instance_id, self.obs_instance_box)
        finally:
            self._obs_name_resetting = False

    def _on_obs_name_changed(self, *_args: object) -> None:
        self._update_obs_save_state()
        if not display_partner_name(self.obs_name.get()):
            self._reset_obs_after_name_cleared()

    def _choose_save_destination(self, name: str, *, parent: tk.Misc | None = None) -> str:
        """决定实测保存是否同步入图鉴。

        内置伙伴：仅追加一条“实测”。
        已有用户扩展：仅追加实测（图鉴已有，无需重复询问）。
        图鉴外伙伴：让用户在“图鉴+实测 / 仅实测 / 取消”之间选择。
        """
        if self._is_builtin_partner(name) or self._is_custom_partner(name):
            return "record"
        choice = messagebox.askyesnocancel(
            APP_TITLE,
            f"“{name}”暂未收录在伙伴图鉴。\n\n"
            "选择“是”：保存到伙伴图鉴，并新增一条实测记录。\n"
            "选择“否”：只保存为实测记录，不加入伙伴图鉴。\n"
            "选择“取消”：不保存。",
            parent=parent or self.master,
            icon="question",
        )
        if choice is None:
            return "cancel"
        return "catalog" if choice else "record"

    def _clear_calc_race_attention(self, *_args: object) -> None:
        self._clear_calc_field_error("race")
        if self._race_focus_job is not None:
            try:
                self.after_cancel(self._race_focus_job)
            except tk.TclError:
                pass
            self._race_focus_job = None

    def _ask_for_calc_race(self) -> None:
        self._mark_calc_field_error("race")
        self.calc_validation_title.configure(text="请先填写种族", style="StrongError.TLabel")
        self.calc_validation_detail.configure(text="种族是成长识别的必要条件。请选择火、雷、水等种族后再推算；若只是留档，可直接保存为实测。", style="Error.TLabel")
        self.calc_race_box.focus_set()

    def _clear_calc(self) -> None:
        job = getattr(self, "_calc_auto_job", None)
        if job:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass
            self._calc_auto_job = None
        self.calc_name_field.set_confirmed("", "未确认")
        self._reset_calc_after_name_cleared()
        self._show_toast("已清空推算面板。", kind="info")

    def _schedule_auto_identify(self, *_args: object) -> None:
        """兼容旧回调入口：v3.3 起恢复实时成长识别。"""
        self._schedule_realtime_identify()

    def _auto_identify(self) -> None:
        """兼容旧方法名：仅做实时成长/候选核验，不刷新结果区。"""
        self._run_realtime_identify()

    def _read_calc_actual(self) -> dict[str, int | None]:
        result: dict[str, int | None] = {}
        for key, variable, label in (("hp", self.calc_hp, "气血"), ("atk", self.calc_atk, "攻击"), ("spd", self.calc_spd, "速度")):
            raw = variable.get().strip()
            if not raw:
                result[key] = None
                continue
            try:
                result[key] = int(raw)
            except ValueError as exc:
                raise ValueError(f"{label}请输入整数。") from exc
        return result

    def _clear_calc_validation(self, detail: str = "需要填写：种族、等级、气血、攻击、速度。第一候选差额越小，数据越可信。") -> None:
        if hasattr(self, "calc_validation_title"):
            self.calc_validation_title.configure(text="等待输入", style="Hint.TLabel")
            self.calc_validation_detail.configure(text=detail, style="Hint.TLabel")

    def _clear_calc_field_error(self, key: str) -> None:
        if not hasattr(self, "calc_required_labels") or key not in self.calc_required_labels:
            return
        try:
            self.calc_required_labels[key].configure(style="TLabel")
            widget = self.calc_required_widgets[key]
            widget.configure(style="TCombobox" if key == "race" else "TEntry")
        except tk.TclError:
            pass

    def _mark_calc_field_error(self, key: str) -> None:
        if not hasattr(self, "calc_required_labels") or key not in self.calc_required_labels:
            return
        try:
            self.calc_required_labels[key].configure(style="RequiredError.TLabel")
            widget = self.calc_required_widgets[key]
            widget.configure(style="Invalid.TCombobox" if key == "race" else "Invalid.TEntry")
        except tk.TclError:
            pass

    def _validate_calc_inputs(self, *, auto: bool) -> bool:
        checks = {
            "race": normalize_race(self.calc_race.get()) != "未确认",
            "level": bool(self.calc_level.get().strip()),
            "hp": bool(self.calc_hp.get().strip()),
            "atk": bool(self.calc_atk.get().strip()),
            "spd": bool(self.calc_spd.get().strip()),
        }
        missing = [key for key, valid in checks.items() if not valid]
        for key in self.calc_required_labels:
            self._clear_calc_field_error(key)
        if missing:
            if auto:
                return False
            for key in missing:
                self._mark_calc_field_error(key)
            labels = {"race": "种族", "level": "等级", "hp": "气血", "atk": "攻击", "spd": "速度"}
            text = "、".join(labels[key] for key in missing)
            self.calc_validation_title.configure(text="请补全必填项", style="StrongError.TLabel")
            self.calc_validation_detail.configure(text=f"缺少：{text}。这些字段会直接影响成长组合与结果，请补全后再推算。", style="Error.TLabel")
            self.calc_required_widgets[missing[0]].focus_set()
            return False
        invalid: list[str] = []
        try:
            validate_level(self.calc_level.get())
        except ValueError:
            invalid.append("level")
        for key, var in (("hp", self.calc_hp), ("atk", self.calc_atk), ("spd", self.calc_spd)):
            try:
                int(var.get().strip())
            except ValueError:
                invalid.append(key)
        if invalid:
            if auto:
                return False
            for key in invalid:
                self._mark_calc_field_error(key)
            labels = {"level": "等级", "hp": "气血", "atk": "攻击", "spd": "速度"}
            text = "、".join(labels[key] for key in invalid)
            self.calc_validation_title.configure(text="必填项格式错误", style="StrongError.TLabel")
            self.calc_validation_detail.configure(text=f"{text}必须填写为整数。请修正红色输入框后重新推算。", style="Error.TLabel")
            self.calc_required_widgets[invalid[0]].focus_set()
            return False
        return True

    def _show_calc_validation(self, diagnosis: Any) -> None:
        style_map = {
            "exact": "Good.TLabel",
            "allowed": "Allowed.TLabel",
            "attention": "Attention.TLabel",
            "level": "StrongError.TLabel",
            "warning": "StrongError.TLabel",
        }
        detail_style = {
            "exact": "Hint.TLabel",
            "allowed": "Allowed.TLabel",
            "attention": "Attention.TLabel",
            "level": "Error.TLabel",
            "warning": "Error.TLabel",
        }.get(diagnosis.grade, "Hint.TLabel")
        self.calc_validation_title.configure(text=diagnosis.title, style=style_map.get(diagnosis.grade, "Hint.TLabel"))
        self.calc_validation_detail.configure(text=diagnosis.message, style=detail_style)

    @staticmethod
    def _candidate_status(rank: int, diagnosis_grade: str) -> tuple[str, str]:
        """返回候选表第一行的分级匹配标签与 Treeview tag。"""
        if rank != 1:
            return "备选", ""
        if diagnosis_grade == "exact":
            return "高度吻合", "exact"
        if diagnosis_grade == "allowed":
            return "允许范围", "allowed"
        if diagnosis_grade == "attention":
            return "建议复核", "attention"
        if diagnosis_grade == "level":
            return "核对等级", "warning"
        if diagnosis_grade == "warning":
            return "差额较大", "warning"
        return "首选", ""

    def _render_candidate_matches(self, matches: list[Any], diagnosis: Any) -> None:
        self.candidate_tree.delete(*self.candidate_tree.get_children())
        for rank, match in enumerate(matches[:3], start=1):
            diff = " / ".join(f"{STAT_LABELS[key]} {value:+d}" for key, value in match.differences.items())
            match_text, tag = self._candidate_status(rank, diagnosis.grade)
            self.candidate_tree.insert(
                "", "end",
                values=(rank, match_text, match.pattern, format_stats(match.prediction), diff or "—", f"{match.score:.3f}"),
                tags=(tag,) if tag else (),
            )

    def _ask_save_after_calculation(self, grade: str) -> None:
        """手动点击“推算”后的保存分流。

        - 当前面板与内测／实测完全重复：不再询问保存；若图鉴缺失，仅询问是否补入图鉴。
        - 当前面板为新记录且核验通过：询问是否保存为实测。
          图鉴外伙伴会继续进入“图鉴＋实测 / 仅实测 / 取消”的既有分流，
          不会因为恢复自动提示而绕开图鉴保存规则。
        """
        if grade not in {"exact", "allowed"}:
            return
        name = display_partner_name(self.calc_name.get())
        if not name:
            return

        # 已记录：静默跳过实测保存；但图鉴缺失仍提供一次补录机会。
        if self._current_calc_record_is_saved():
            if self._current_calc_partner_missing_from_catalog():
                self._add_current_calc_partner_to_catalog(ask=True)
            return

        # 图鉴已有伙伴：仅确认是否把“当前真实面板”新增为一条实测。
        if self._is_builtin_partner(name) or self._is_custom_partner(name):
            accepted = messagebox.askyesno(
                APP_TITLE,
                f"当前面板核验通过：{name}。\n\n是否保存为一条新的实测记录？",
                parent=self.master,
                default="yes",
            )
            if accepted:
                self._save_calc_record(destination="record")
            return

        # 图鉴外伙伴：沿用三选一保存去向，避免连续弹两个确认框。
        destination = self._choose_save_destination(name)
        if destination != "cancel":
            self._save_calc_record(destination=destination)

    def _calculate(self, auto: bool = False) -> None:
        """计算成长匹配。

        auto=True 用于输入完成后的实时识别：更新成长/候选/核验，但不刷新结果行、
        不触发保存询问；手动点击“推算”才生成结果并执行保存流程。
        """
        if not self._validate_calc_inputs(auto=auto):
            return
        try:
            level = validate_level(self.calc_level.get())
            race = normalize_race(self.calc_race.get())
            quality = normalize_quality(self.calc_quality.get())
            actual = self._read_calc_actual()
            matches = infer_patterns(
                self.catalog, race, quality, level, actual,
                quality_multipliers=self.quality_multipliers,
            )
            diagnosis = diagnose_input(
                self.catalog, race, quality, level, actual, matches,
                quality_multipliers=self.quality_multipliers,
            )
            if auto or self.calc_pattern.get() == "待自动识别":
                selected = matches[0].pattern
                self.calc_pattern.set(selected)
            else:
                selected = self.calc_pattern.get()
            if selected not in {p[0] for p in PATTERNS}:
                selected = matches[0].pattern
                self.calc_pattern.set(selected)
            self._show_calc_validation(diagnosis)
            self._render_candidate_matches(matches, diagnosis)
        except ValueError as exc:
            if not auto:
                self.calc_validation_title.configure(text="暂不能推算", style="StrongError.TLabel")
                self.calc_validation_detail.configure(text=str(exc), style="Error.TLabel")
            return

        if auto:
            # 实时成长识别不清除、不覆盖上一次结果。
            self._mark_calc_result_stale()
            return

        self._set_calc_result_save_action(diagnosis.grade)
        self._render_prediction_rows(
            race=race,
            pattern=selected,
            current_quality=quality,
            current_level=level,
            validation_grade=diagnosis.grade,
        )
        self._offer_catalog_race_supplement(diagnosis.grade)
        self._ask_save_after_calculation(diagnosis.grade)
        # 结果记录区始终保留固定可见高度；数据较多时仅由结果表内部滚动条承载。
        # 不再滚动整个成长推算页面，避免大屏也出现多余的页面级滚动条。

    def _apply_prediction_to_calc(self, event: object | None = None) -> str | None:
        """双击结果行：将该行预计等级、品质与血攻速回填到当前面板。"""
        # 双击“保存”列不做回填，避免点击保存后又把面板二次改写。
        if isinstance(event, tk.Event) and hasattr(self, "pred_tree"):
            try:
                if self.pred_tree.identify_column(event.x) == "#8":
                    return "break"
            except tk.TclError:
                return "break"
        selection = self.pred_tree.selection() if hasattr(self, "pred_tree") else ()
        if not selection:
            return "break" if event is not None else None
        values = self.pred_tree.item(selection[0], "values")
        if len(values) < 6:
            return "break" if event is not None else None
        try:
            level = int(str(values[1]).replace("Lv.", "").strip())
            # 结果展示是“橙心/紫心”等；normalize_quality 会转换为面板下拉框需要的单字。
            quality = normalize_quality(values[2])
            if quality not in QUALITY_ORDER:
                raise ValueError("无效品质")
            hp, atk, spd = (int(values[3]), int(values[4]), int(values[5]))
        except (TypeError, ValueError):
            self._show_toast("该结果行没有可回填的完整数值。", kind="warning")
            return "break" if event is not None else None
        self.calc_quality.set(quality)
        self.calc_level.set(str(level))
        self.calc_hp.set(str(hp))
        self.calc_atk.set(str(atk))
        self.calc_spd.set(str(spd))
        self._show_toast(f"已将 Lv.{level} {QUALITY_LABELS.get(quality, quality)} 的预计属性填入面板。", kind="info")
        return "break" if event is not None else None

    def _render_prediction_rows(
        self,
        *,
        race: str,
        pattern: str,
        current_quality: str,
        current_level: int,
        validation_grade: str,
    ) -> None:
        """按“品质上限 → 当前品质动态中点 → 下一级”展示结果，并给每一行独立保存入口。"""
        self.pred_tree.delete(*self.pred_tree.get_children())
        self._prediction_rows.clear()
        current_quality = normalize_quality(current_quality)
        try:
            q_index = QUALITY_ORDER.index(current_quality)
        except ValueError:
            q_index = QUALITY_ORDER.index("橙")
        qualities = QUALITY_ORDER[: q_index + 1]
        rows: list[tuple[str, int, str, str]] = []
        for quality in qualities:
            label = "最高上限" if quality == "紫" else "品质上限"
            rows.append((label, 25, quality, "top" if quality == "紫" else ""))

        refs = result_reference_levels(current_level)
        if refs["median"] is not None:
            rows.append(("中位参考", int(refs["median"]), current_quality, "current"))
        if refs["next"] is not None:
            rows.append(("下一级参考", int(refs["next"]), current_quality, "current"))

        name = display_partner_name(self.calc_name.get())
        requested_instance = str(self.calc_instance_id.get() or "").strip()
        seen: set[tuple[int, str]] = set()
        for label, level, quality, tag in rows:
            key = (level, quality)
            if key in seen:
                continue
            seen.add(key)
            try:
                stats = predict_stats(
                    self.catalog, race, pattern, quality, level,
                    quality_multipliers=self.quality_multipliers,
                )
                hp, atk, spd = stats["hp"], stats["atk"], stats["spd"]
                note = "当前生效倍率"
            except ValueError:
                hp = atk = spd = "—"
                note = "品质倍率待校准"
            payload: dict[str, Any] = {
                "name": name,
                "instance_id": requested_instance,
                "race": race,
                "quality": quality,
                "pattern": pattern,
                "level": level,
                "hp": hp,
                "atk": atk,
                "spd": spd,
                "note": f"推算结果：{label}",
                "grade": validation_grade,
            }
            action = self._prediction_action_text(payload)
            iid = self.pred_tree.insert(
                "", "end",
                values=(label, f"Lv.{level}", QUALITY_LABELS.get(quality, quality), hp, atk, spd, note, action),
                tags=(tag,) if tag else (),
            )
            self._prediction_rows[iid] = payload

    def _append_user_observation(self, row: dict[str, Any], *, add_to_catalog: bool = False) -> bool:
        """追加实测；只有用户明确选择时才把图鉴外伙伴写入扩展图鉴。"""
        created_catalog_entry = False
        if add_to_catalog:
            created_catalog_entry = self._ensure_custom_catalog_partner(row.get("name", ""), row.get("race", ""))
        elif not self._is_builtin_partner(row.get("name", "")) and not self._is_custom_partner(row.get("name", "")):
            # 避免旧兼容迁移逻辑在下次启动时把“仅实测”的伙伴自动加回图鉴。
            row["catalog_opt_out"] = True
        self.user_observations.append(row)
        self.all_observations = [*SEED_OBSERVATIONS, *self.user_observations]
        save_user_observations(self.user_observations)
        if hasattr(self, "record_keyword"):
            self.record_keyword.set("")
        self._render_obs(select_user_index=len(self.user_observations) - 1)
        if hasattr(self, "lookup_tree"):
            self._render_lookup()
        return created_catalog_entry

    def _quality_calibration_hint(self, quality: str) -> str:
        """四个品质均已固定；保留方法名兼容既有保存流程。"""
        return ""

    def _open_records(self) -> None:
        """从推算页快速进入记录页。"""
        self.notebook.select(self.obs_tab)
        try:
            self.record_keyword_entry.focus_set()
        except tk.TclError:
            pass

    def _save_calc_record(self, *, destination: str | None = None) -> None:
        """保存通过核验的推算面板为实测记录。

        推算页不再提供常驻保存按钮：只有点击“推算”且结果处于高度吻合或允许范围内，
        才会在结果区出现本按钮，避免把尚未验证的输入误保存。
        """
        try:
            if self._calc_last_validation_grade not in {"exact", "allowed"} or self._calc_last_fingerprint != self._current_calc_fingerprint():
                raise ValueError("请先点击“推算”，并在核验显示“高度吻合”或“允许范围内”后再保存。")
            name = display_partner_name(self.calc_name.get())
            if not name:
                raise ValueError("请先填写伙伴名称。")
            # 已有完全相同的实测或内测时不重复写入；若图鉴缺失，仍可补入图鉴。
            if self._current_calc_record_is_saved():
                if self._current_calc_partner_missing_from_catalog():
                    self._add_current_calc_partner_to_catalog(ask=True)
                return
            level = validate_level(self.calc_level.get())
            actual = {
                "hp": self._required_int(self.calc_hp.get(), "气血"),
                "atk": self._required_int(self.calc_atk.get(), "攻击"),
                "spd": self._required_int(self.calc_spd.get(), "速度"),
            }
            race = normalize_race(self.calc_race.get())
            quality = normalize_quality(self.calc_quality.get())
            pattern = self.calc_pattern.get()
            note = self.calc_note.get().strip() or "推算页留档"
            if race == "未确认":
                pattern = "未确认"
                note += "（种族未确认）"
            elif quality in self.quality_multipliers and pattern == "待自动识别":
                pattern = infer_patterns(
                    self.catalog, race, quality, level, actual,
                    quality_multipliers=self.quality_multipliers,
                )[0].pattern
                self.calc_pattern.set(pattern)
                note += f"（自动识别：{pattern}）"
            elif pattern == "待自动识别":
                pattern = "未确认"
                note += "（未能自动识别成长组合）"
            if destination is None:
                destination = self._choose_save_destination(name)
            if destination == "cancel":
                return
            instance_id, created_instance = self._resolve_instance_id(name, self.calc_instance_id.get())
            row = {"name": name, "instance_id": instance_id, "race": race, "quality": quality, "pattern": pattern, "level": level, **actual, "note": note}
            created = self._append_user_observation(row, add_to_catalog=(destination == "catalog"))
            self._refresh_instance_selector(self.calc_name, self.calc_instance_id, self.calc_instance_box, keep_current=True)
            self.calc_instance_id.set(instance_id)
            instance_note = f"｜个体 {instance_id}" + ("（新建）" if created_instance else "")
            if self._is_builtin_partner(name):
                message = f"已保存 {name} Lv.{level}{instance_note}｜已新增实测记录"
            elif created:
                message = f"已保存 {name} Lv.{level}{instance_note}｜已加入图鉴与实测"
            elif destination == "record" and not self._is_custom_partner(name):
                message = f"已保存 {name} Lv.{level}{instance_note}｜仅保存实测"
            else:
                message = f"已保存 {name} Lv.{level}{instance_note}｜已新增实测"
            message += self._quality_calibration_hint(quality)
            self._show_toast(message)
            self._set_calc_result_save_action(self._calc_last_validation_grade or "exact")
        except ValueError as exc:
            self._show_toast(str(exc), kind="warning")

    def _build_obs_tab(self) -> None:
        # 记录页的核心是“实测 vs 模型”核验：上方展示选中记录的预计、实际和差额；
        # 下方固定新增区，避免在 1152×864 下被表格挤出可视范围。
        check_box = ttk.LabelFrame(self.obs_body, text="模型校验", padding=7 if self.compact_layout else 9)
        check_box.pack(fill="x", pady=(0, 8))
        header = ttk.Frame(check_box)
        header.pack(fill="x")
        self.obs_check_title = ttk.Label(header, text="从列表选择一条记录查看模型差额", style="Section.TLabel")
        self.obs_check_title.pack(side="left")
        ttk.Button(header, text="品质校准", command=self._open_quality_calibration).pack(side="right")

        metrics = ttk.Frame(check_box)
        metrics.pack(fill="x", pady=(7, 3))
        self.obs_check_pred = ttk.Label(metrics, text="预计：—", style="Locked.TLabel", width=24)
        self.obs_check_actual = ttk.Label(metrics, text="实际：—", style="Locked.TLabel", width=24)
        self.obs_check_diff = ttk.Label(metrics, text="差额：—", style="Locked.TLabel", width=24)
        self.obs_check_pred.pack(side="left", padx=(0, 8))
        self.obs_check_actual.pack(side="left", padx=(0, 8))
        self.obs_check_diff.pack(side="left")
        self.obs_check_detail = ttk.Label(
            check_box,
            text="差额 = 实际 − 预计。紫、橙、蓝、绿四个品质均按当前生效倍率参与校验。",
            style="Hint.TLabel", wraplength=1040, justify="left",
        )
        self.obs_check_detail.pack(anchor="w", pady=(4, 0))

        form = ttk.LabelFrame(self.obs_body, text="新增实测", padding=7 if self.compact_layout else 10)
        form.pack(side="bottom", fill="x", pady=(10, 0))
        self.obs_name = tk.StringVar(); self._obs_name_resetting = False; self.obs_instance_id = tk.StringVar(value="新建（请先填写名称）"); self.obs_race = tk.StringVar(value="未确认"); self.obs_quality = tk.StringVar(value="橙")
        self.obs_level = tk.StringVar(value="25"); self.obs_hp = tk.StringVar(); self.obs_atk = tk.StringVar(); self.obs_spd = tk.StringVar()
        self.obs_pattern = tk.StringVar(value="自动识别"); self.obs_note = tk.StringVar(value="用户新增实测")
        self.obs_name_field = self._make_name_field(form, self.obs_name, self.obs_race)
        self._field(form, 0, 0, "名称：", self.obs_name_field)
        self._field(form, 0, 2, "种族：", ttk.Combobox(form, textvariable=self.obs_race, values=self.race_choices, state="readonly", width=8))
        self._field(form, 0, 4, "品质：", ttk.Combobox(form, textvariable=self.obs_quality, values=QUALITY_ORDER, state="readonly", width=8))
        self.obs_instance_box = ttk.Combobox(form, textvariable=self.obs_instance_id, values=["新建（请先填写名称）"], state="readonly", width=19)
        obs_id_label = ttk.Frame(form)
        ttk.Label(obs_id_label, text="个体ID：").pack(side="left")
        self._instance_help_marker(obs_id_label).pack(side="left", padx=(4, 0))
        obs_id_label.grid(row=0, column=6, sticky="w", padx=(0, 4), pady=4)
        self.obs_instance_box.grid(row=0, column=7, sticky="w", padx=(0, 14), pady=4)
        self._field(form, 1, 0, "等级：", ttk.Entry(form, textvariable=self.obs_level, width=10))
        self._field(form, 1, 2, "气血：", ttk.Entry(form, textvariable=self.obs_hp, width=10))
        self._field(form, 1, 4, "攻击：", ttk.Entry(form, textvariable=self.obs_atk, width=10))
        self._field(form, 1, 6, "速度：", ttk.Entry(form, textvariable=self.obs_spd, width=10))
        self._field(form, 2, 0, "成长：", ttk.Combobox(form, textvariable=self.obs_pattern, values=["自动识别", "未确认", *(p[0] for p in PATTERNS)], state="readonly", width=18))
        self._field(form, 2, 2, "备注：", ttk.Entry(form, textvariable=self.obs_note, width=42))
        self.obs_save_button = ttk.Button(form, text="保存", command=self._save_obs, style="Primary.TButton")
        self.obs_save_button.grid(row=2, column=6, sticky="w", pady=4)
        self.obs_name.trace_add("write", self._on_obs_name_changed)
        self._bind_instance_selector(self.obs_name, self.obs_instance_id, self.obs_instance_box)
        self._update_obs_save_state()

        table = ttk.LabelFrame(self.obs_body, text="实测记录  ·  实测：浅蓝  ｜  内测：浅紫", padding=7 if self.compact_layout else 10)
        table.pack(fill="both", expand=True)
        toolbar = ttk.Frame(table); toolbar.pack(fill="x", pady=(0, 8))
        self.record_keyword = tk.StringVar()
        ttk.Label(toolbar, text="查找：").pack(side="left")
        self.record_keyword_entry = ttk.Entry(toolbar, textvariable=self.record_keyword, width=26); self.record_keyword_entry.pack(side="left", padx=(0, 8))
        ttk.Button(toolbar, text="填入新增", command=self._fill_selected_observation_to_new, style="Primary.TButton").pack(side="left")
        ttk.Button(toolbar, text="推算", command=self._load_selected_observation_to_calc).pack(side="left", padx=(7, 0))
        ttk.Button(toolbar, text="删除", command=self._delete_selected_observation, style="Danger.TButton").pack(side="left", padx=7)
        ttk.Button(toolbar, text="清空", command=lambda: self.record_keyword.set("")).pack(side="left")
        self.record_keyword.trace_add("write", lambda *_args: self._render_obs())
        cols = ("source", "name", "instance", "race", "quality", "pattern", "level", "hp", "atk", "spd", "check", "note")
        self.obs_tree = ttk.Treeview(table, columns=cols, show="headings", height=self._observation_rows_visible, selectmode="browse")
        labels = {"source":"来源", "name":"名称", "instance":"个体ID", "race":"种族", "quality":"品质", "pattern":"成长", "level":"等级", "hp":"血", "atk":"攻", "spd":"速", "check":"校验", "note":"备注"}
        widths = {"source":50,"name":92,"instance":92,"race":44,"quality":48,"pattern":122,"level":45,"hp":52,"atk":52,"spd":52,"check":106,"note":218}
        for col in cols:
            self.obs_tree.heading(col, text=labels[col]); self.obs_tree.column(col, width=widths[col], anchor="center" if col not in {"note"} else "w", stretch=(col == "note"))
        # 记录来源用稳定底色区分：实测为浅蓝，内测为浅紫。
        # 核验结论仍在“校验”列中完整展示，避免状态色覆盖来源识别。
        self.obs_tree.tag_configure("actual", foreground="#0B5F84", background="#EAF7FC")
        self.obs_tree.tag_configure("internal", foreground="#613C83", background="#F3ECFA")
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.obs_tree.yview); self.obs_tree.configure(yscrollcommand=scroll.set)
        self.obs_tree.pack(side="left", fill="both", expand=True); scroll.pack(side="right", fill="y")
        self.obs_tree.bind("<Double-1>", self._fill_selected_observation_to_new)
        self.obs_tree.bind("<<TreeviewSelect>>", self._update_selected_observation_check)
        self._render_obs()

    def _required_int(self, value: str, label: str) -> int:
        try:
            return int(value.strip())
        except ValueError as exc:
            raise ValueError(f"请填写有效的{label}整数。") from exc

    def _save_obs(self) -> None:
        try:
            name = display_partner_name(self.obs_name.get())
            if not name:
                raise ValueError("请先填写伙伴名称。")
            level = validate_level(self.obs_level.get())
            actual = {
                "hp": self._required_int(self.obs_hp.get(), "气血"),
                "atk": self._required_int(self.obs_atk.get(), "攻击"),
                "spd": self._required_int(self.obs_spd.get(), "速度"),
            }
            race = normalize_race(self.obs_race.get())
            quality = normalize_quality(self.obs_quality.get())
            pattern = self.obs_pattern.get()
            suffix = ""
            if race == "未确认":
                pattern = "未确认" if pattern == "自动识别" else pattern
                suffix = "（种族未确认，未参与模型匹配）"
            elif pattern == "自动识别":
                if quality in self.quality_multipliers:
                    pattern = infer_patterns(
                        self.catalog, race, quality, level, actual,
                        quality_multipliers=self.quality_multipliers,
                    )[0].pattern
                    suffix = f"（保存时自动识别：{pattern}）"
                else:
                    pattern = "未确认"
                    suffix = "（未能自动识别成长组合）"
            instance_id, created_instance = self._resolve_instance_id(name, self.obs_instance_id.get())
            row = {
                "name": name, "instance_id": instance_id, "race": race, "quality": quality, "pattern": pattern,
                "level": level, **actual,
                "note": (self.obs_note.get().strip() or "用户新增实测") + suffix,
            }
            # 新增实测与已有记录完全一致时，静默忽略：不弹保存去向，也不重复写入。
            if self._observation_exists(row):
                return
            destination = self._choose_save_destination(name)
            if destination == "cancel":
                return
            created = self._append_user_observation(row, add_to_catalog=(destination == "catalog"))
            self._refresh_instance_selector(self.obs_name, self.obs_instance_id, self.obs_instance_box, keep_current=True)
            self.obs_instance_id.set(instance_id)
            instance_note = f"｜个体 {instance_id}" + ("（新建）" if created_instance else "")
            if self._is_builtin_partner(name):
                message = f"已保存 {name} Lv.{level}{instance_note}｜已新增实测记录"
            elif created:
                message = f"已保存 {name} Lv.{level}{instance_note}｜已加入图鉴与实测"
            elif destination == "record" and not self._is_custom_partner(name):
                message = f"已保存 {name} Lv.{level}{instance_note}｜仅保存实测"
            else:
                message = f"已保存 {name} Lv.{level}{instance_note}｜已新增实测"
            message += self._quality_calibration_hint(quality)
            self._show_toast(message)
        except ValueError as exc:
            self._show_toast(str(exc), kind="warning")

    def _record_matches(self, row: dict[str, Any]) -> bool:
        """记录页的查找口径：名称、拼音首字母、种族、品质、成长、备注。"""
        key = compact_text(self.record_keyword.get())
        if not key:
            return True
        name = display_partner_name(row.get("name", ""))
        searchable = compact_text(" ".join([
            name,
            str(row.get("race", "")),
            str(row.get("quality", "")),
            str(row.get("pattern", "")),
            str(row.get("instance_id", "")),
            str(row.get("level", "")),
            str(row.get("note", "")),
        ]))
        from app.name_search import pinyin_initials
        return key in searchable or key in compact_text(pinyin_initials(name))

    def _record_model_text(self, row: dict[str, Any]) -> str:
        """列表中的简短核验状态；完整预计/实际/差额显示在上方模型校验区。"""
        check = evaluate_observation(self.catalog, row, quality_multipliers=self.quality_multipliers)
        if check.differences:
            compact = "/".join(f"{value:+d}" for value in (check.differences["hp"], check.differences["atk"], check.differences["spd"]))
            return f"{check.title} {compact}"
        return check.title

    def _render_obs(self, *, select_user_index: int | None = None) -> None:
        if not hasattr(self, "obs_tree"):
            return
        self.obs_tree.delete(*self.obs_tree.get_children())
        self._record_item_map.clear()

        # “实测”放在前面且按最近保存优先；内测样本放在后面作模型对照。
        for index in reversed(range(len(self.user_observations))):
            row = self.user_observations[index]
            if not self._record_matches(row):
                continue
            iid = f"user-{index}"
            source = "实测"
            self._record_item_map[iid] = (source, index, row)
            check = evaluate_observation(self.catalog, row, quality_multipliers=self.quality_multipliers)
            self.obs_tree.insert("", "end", iid=iid, values=(
                source, display_partner_name(row.get("name", "")), str(row.get("instance_id", "") or "—"), normalize_race(row.get("race", "")),
                QUALITY_LABELS.get(normalize_quality(row.get("quality", "")), normalize_quality(row.get("quality", ""))), row.get("pattern", ""),
                row.get("level", ""), row.get("hp", ""), row.get("atk", ""), row.get("spd", ""),
                self._record_model_text(row), str(row.get("note", "")),
            ), tags=("actual",))

        for index, row in enumerate(SEED_OBSERVATIONS):
            if not self._record_matches(row):
                continue
            iid = f"seed-{index}"
            self._record_item_map[iid] = ("内测", index, row)
            check = evaluate_observation(self.catalog, row, quality_multipliers=self.quality_multipliers)
            self.obs_tree.insert("", "end", iid=iid, values=(
                "内测", display_partner_name(row.get("name", "")), str(row.get("instance_id", "") or "—"), normalize_race(row.get("race", "")),
                QUALITY_LABELS.get(normalize_quality(row.get("quality", "")), normalize_quality(row.get("quality", ""))), row.get("pattern", ""),
                row.get("level", ""), row.get("hp", ""), row.get("atk", ""), row.get("spd", ""),
                self._record_model_text(row), str(row.get("note", "")),
            ), tags=("internal",))

        if select_user_index is not None:
            iid = f"user-{select_user_index}"
            if self.obs_tree.exists(iid):
                self.obs_tree.selection_set(iid)
                self.obs_tree.focus(iid)
                self.obs_tree.see(iid)
        self._update_selected_observation_check()

    def _update_selected_observation_check(self, _event: object | None = None) -> None:
        """刷新实测记录上方的“预计 / 实际 / 差额”校验区。"""
        if not hasattr(self, "obs_check_title"):
            return
        selection = self.obs_tree.selection() if hasattr(self, "obs_tree") else ()
        if not selection or selection[0] not in self._record_item_map:
            self.obs_check_title.configure(text="从列表选择一条记录查看模型差额", style="Section.TLabel")
            self.obs_check_pred.configure(text="预计：—", style="Locked.TLabel")
            self.obs_check_actual.configure(text="实际：—", style="Locked.TLabel")
            self.obs_check_diff.configure(text="差额：—", style="Locked.TLabel")
            self.obs_check_detail.configure(
                text="差额 = 实际 − 预计。紫、橙、蓝、绿四个品质均按当前生效倍率参与校验。",
                style="Hint.TLabel",
            )
            return
        source, _index, row = self._record_item_map[selection[0]]
        check = evaluate_observation(self.catalog, row, quality_multipliers=self.quality_multipliers)
        name = display_partner_name(row.get("name", ""))
        title_style = {
            "exact": "Good.TLabel",
            "allowed": "Allowed.TLabel",
            "attention": "Attention.TLabel",
            "uncalibrated": "Caution.TLabel",
            "warning": "Error.TLabel",
        }.get(check.state, "Section.TLabel")
        self.obs_check_title.configure(
            text=f"{source}｜{name}｜个体 {row.get('instance_id', '—') or '—'}｜Lv.{row.get('level', '—')} {QUALITY_LABELS.get(normalize_quality(row.get('quality', '')), normalize_quality(row.get('quality', '')))}｜{check.title}",
            style=title_style,
        )
        actual = {key: row.get(key) for key in ("hp", "atk", "spd")}
        self.obs_check_actual.configure(text=f"实际：{format_stats(actual)}", style="Locked.TLabel")
        if check.prediction is not None:
            self.obs_check_pred.configure(text=f"预计：{format_stats(check.prediction)}", style="Locked.TLabel")
        else:
            self.obs_check_pred.configure(text="预计：—", style="Locked.TLabel")
        if check.differences is not None:
            diff_text = " / ".join(f"{value:+d}" for value in (check.differences["hp"], check.differences["atk"], check.differences["spd"]))
            self.obs_check_diff.configure(text=f"差额：{diff_text}", style="Locked.TLabel")
        else:
            self.obs_check_diff.configure(text="差额：—", style="Locked.TLabel")
        detail_style = {
            "exact": "Hint.TLabel",
            "allowed": "Allowed.TLabel",
            "attention": "Attention.TLabel",
            "uncalibrated": "Caution.TLabel",
            "warning": "Error.TLabel",
        }.get(check.state, "Hint.TLabel")
        self.obs_check_detail.configure(text=check.message, style=detail_style)

    def _open_quality_calibration(self) -> None:
        """紧凑的四品质倍率校验窗口。

        说明信息收纳至标题旁的悬浮问号，卡片采用 2×2 布局，避免旧版
        四张纵向卡片在 1152×864 默认窗口下显得过高、留白过多。
        """
        dialog = tk.Toplevel(self.master)
        dialog.withdraw()
        dialog.title("品质校验 · 紫 / 橙 / 蓝 / 绿")
        dialog.transient(self.master)
        dialog.resizable(False, False)
        dialog.configure(background=self.colors["page"])
        _apply_developer_window_icon(dialog)

        outer = ttk.Frame(dialog, padding=12)
        outer.pack(fill="both", expand=True)

        heading = ttk.Frame(outer)
        heading.pack(fill="x")
        ttk.Label(heading, text="品质校验", style="Header.TLabel").pack(side="left")
        help_marker = tk.Label(
            heading,
            text="?",
            width=2,
            padx=2,
            pady=1,
            background="#E8F5FD",
            foreground="#1C6F9F",
            font=("Microsoft YaHei UI", 9, "bold"),
            cursor="question_arrow",
            relief="flat",
        )
        help_marker.pack(side="left", padx=(7, 0))
        quality_help = HoverTip(
            help_marker,
            "品质校验会使用当前全部“内测＋实测”重新拟合成长倍率。\n\n"
            "紫心、橙心、蓝心、绿心均可重新估算并保存。保存后，最新倍率会立即用于成长识别、推算与实测差额校验；不会改动内置图鉴或内测原始数据。\n\n"
            "四种内置参考：紫 1.1000｜橙 1.0000｜蓝 0.8500｜绿 0.7000。\n"
            "蓝心参考来自小武士、楚焰鼠跨等级内测；绿心参考来自黄色小松鼠、金花鼠、金色腾云兽内测。",
            delay_ms=260,
        )
        help_marker._hover_tip = quality_help  # type: ignore[attr-defined]

        estimate_cache: dict[str, Any] = {}
        card_state: dict[str, dict[str, Any]] = {}

        cards = ttk.Frame(outer)
        cards.pack(fill="both", expand=True, pady=(9, 8))
        cards.columnconfigure(0, weight=1)
        cards.columnconfigure(1, weight=1)

        def source_text(quality: str) -> str:
            saved = self.quality_calibrations.get(quality)
            if saved and saved.get("source") == "latest_estimate":
                return "已保存估算"
            return "内置基准"

        def refresh_card(quality: str) -> None:
            state = card_state[quality]
            try:
                estimate = estimate_quality_multiplier(self.catalog, quality, self.all_observations)
            except ValueError as exc:
                state["estimate_var"].set(f"暂无法估算：{exc}")
                state["save_button"].configure(state="disabled")
                return
            estimate_cache[quality] = estimate
            current = self.quality_multipliers.get(quality, QUALITY_MULTIPLIERS[quality])
            state["effective_var"].set(f"当前：{current:.4f}（{source_text(quality)}）")
            if estimate.multiplier is None:
                state["estimate_var"].set(estimate.message)
                state["save_button"].configure(state="disabled")
                return
            state["estimate_var"].set(
                f"估算：{estimate.multiplier:.4f}　{estimate.record_count} 条 / {estimate.partner_count} 个体　"
                f"平均差额 {estimate.mean_abs_difference:.2f}"
            )
            state["save_button"].configure(state="normal")

        def save_estimate(quality: str) -> None:
            estimate = estimate_cache.get(quality)
            if estimate is None or estimate.multiplier is None:
                refresh_card(quality)
                estimate = estimate_cache.get(quality)
            if estimate is None or estimate.multiplier is None:
                self._show_toast(f"{QUALITY_LABELS[quality]}暂无可保存的估算值。", kind="warning")
                return
            updated = dict(self.quality_calibrations)
            updated[quality] = {
                "multiplier": round(float(estimate.multiplier), 4),
                "source": "latest_estimate",
                "record_count": int(estimate.record_count),
                "partner_count": int(estimate.partner_count),
                "mean_abs_difference": round(float(estimate.mean_abs_difference or 0.0), 4),
            }
            save_quality_calibrations(updated)
            self.quality_calibrations = load_quality_calibrations()
            self.quality_multipliers = resolve_quality_multipliers(self.quality_calibrations)
            refresh_card(quality)
            self._render_obs()
            try:
                self._calculate(auto=True)
            except Exception:
                pass
            self._show_toast(f"已保存 {QUALITY_LABELS[quality]}最新成长倍率：{estimate.multiplier:.4f}。")

        def restore_baseline(quality: str) -> None:
            if quality not in self.quality_calibrations:
                self._show_toast(f"{QUALITY_LABELS[quality]}当前已经使用内置基准。", kind="info")
                return
            updated = dict(self.quality_calibrations)
            updated.pop(quality, None)
            save_quality_calibrations(updated)
            self.quality_calibrations = load_quality_calibrations()
            self.quality_multipliers = resolve_quality_multipliers(self.quality_calibrations)
            refresh_card(quality)
            self._render_obs()
            try:
                self._calculate(auto=True)
            except Exception:
                pass
            self._show_toast(f"已恢复 {QUALITY_LABELS[quality]}内置基准：{QUALITY_MULTIPLIERS[quality]:.4f}。", kind="info")

        for index, quality in enumerate(QUALITY_ORDER):
            card = ttk.LabelFrame(cards, text=f"{QUALITY_LABELS[quality]}倍率", padding=8)
            card.grid(row=index // 2, column=index % 2, sticky="nsew", padx=(0 if index % 2 == 0 else 5, 5 if index % 2 == 0 else 0), pady=(0 if index < 2 else 6, 0))
            baseline_var = tk.StringVar(value=f"基准：{QUALITY_MULTIPLIERS[quality]:.4f}")
            effective_var = tk.StringVar()
            estimate_var = tk.StringVar(value="正在读取内测＋实测…")
            ttk.Label(card, textvariable=baseline_var, style="Section.TLabel").pack(anchor="w")
            ttk.Label(card, textvariable=effective_var, style="Good.TLabel").pack(anchor="w", pady=(2, 0))
            ttk.Label(card, textvariable=estimate_var, style="Allowed.TLabel", wraplength=360, justify="left").pack(anchor="w", pady=(4, 0))
            row = ttk.Frame(card)
            row.pack(fill="x", pady=(7, 0))
            ttk.Button(row, text="重新估算", command=lambda q=quality: refresh_card(q)).pack(side="left")
            save_button = ttk.Button(row, text="保存估算", command=lambda q=quality: save_estimate(q), style="Primary.TButton", state="disabled")
            save_button.pack(side="left", padx=(6, 0))
            ttk.Button(row, text="恢复基准", command=lambda q=quality: restore_baseline(q)).pack(side="left", padx=(6, 0))
            card_state[quality] = {
                "effective_var": effective_var,
                "estimate_var": estimate_var,
                "save_button": save_button,
            }
            refresh_card(quality)

        footer = ttk.Frame(outer)
        footer.pack(fill="x")
        ttk.Button(footer, text="关闭", command=dialog.destroy).pack(side="right")
        dialog.update_idletasks()
        # 约 820×410；在默认 1152×864 主窗口中完整可见。
        dialog.geometry(f"{max(820, dialog.winfo_reqwidth())}x{max(410, dialog.winfo_reqheight())}")
        self._center_dialog_in_main_window(dialog)
        dialog.deiconify()
        dialog.grab_set()

    def _selected_record(self) -> tuple[str, int, dict[str, Any]] | None:
        selection = self.obs_tree.selection()
        if not selection:
            messagebox.showinfo(APP_TITLE, "请先在记录列表中选中一条。")
            return None
        item = self._record_item_map.get(selection[0])
        if item is None:
            messagebox.showinfo(APP_TITLE, "这条记录不存在或已被刷新。")
            return None
        return item

    def _fill_selected_observation_to_new(self, _event: object | None = None) -> str | None:
        """双击记录后回填到“新增实测”，便于同一只伙伴继续补录等级数据。

        这里不会立即保存：使用者可以先改等级/属性/备注，再确认保存。个体 ID
        会完整带入；因此同名伙伴的数据不会混到另一只个体上。
        """
        selected = self._selected_record()
        if selected is None:
            return "break" if _event is not None else None
        source, _index, row = selected
        name = display_partner_name(row.get("name", ""))
        race = normalize_race(row.get("race", ""))
        self.obs_name_field.set_confirmed(name, race if race in self.races else "未确认")
        self._refresh_instance_selector(self.obs_name, self.obs_instance_id, self.obs_instance_box, keep_current=True)
        loaded_instance = str(row.get("instance_id", "")).strip()
        selector_values = set(self.obs_instance_box.cget("values"))
        if loaded_instance and loaded_instance in selector_values:
            self.obs_instance_id.set(loaded_instance)
        else:
            self._select_new_instance(self.obs_name, self.obs_instance_id, self.obs_instance_box)
        self.obs_quality.set(normalize_quality(row.get("quality", "橙")))
        self.obs_level.set(str(row.get("level", "25")))
        self.obs_hp.set(str(row.get("hp", "")))
        self.obs_atk.set(str(row.get("atk", "")))
        self.obs_spd.set(str(row.get("spd", "")))
        pattern = str(row.get("pattern", "自动识别"))
        valid_patterns = {"自动识别", "未确认", *(item[0] for item in PATTERNS)}
        self.obs_pattern.set(pattern if pattern in valid_patterns else "自动识别")
        self.obs_note.set(str(row.get("note", "")) or "用户新增实测")
        self._show_toast(
            f"已填入新增实测：{name} Lv.{row.get('level', '')}｜个体 {self.obs_instance_id.get()}。可修改后保存。",
            kind="info",
        )
        return "break" if _event is not None else None

    def _load_selected_observation_to_calc(self, _event: object | None = None) -> str | None:
        selected = self._selected_record()
        if selected is None:
            return "break" if _event is not None else None
        source, _index, row = selected
        name = display_partner_name(row.get("name", ""))
        race = normalize_race(row.get("race", ""))
        self.calc_name_field.set_confirmed(name, race if race in self.races else "未确认")
        loaded_instance = str(row.get("instance_id", "")).strip()
        # 内测与实测都使用统一的“拼音首字母 + 顺序”个体 ID。
        # 因此载入任一记录时，都可以继续沿用同一只伙伴的 ID。
        self._refresh_instance_selector(self.calc_name, self.calc_instance_id, self.calc_instance_box, keep_current=True)
        selector_values = set(self.calc_instance_box.cget("values"))
        if loaded_instance and loaded_instance in selector_values:
            self.calc_instance_id.set(loaded_instance)
        else:
            self._select_new_instance(self.calc_name, self.calc_instance_id, self.calc_instance_box)
        self.calc_quality.set(normalize_quality(row.get("quality", "橙")))
        self.calc_level.set(str(row.get("level", "25")))
        self.calc_hp.set(str(row.get("hp", "")))
        self.calc_atk.set(str(row.get("atk", "")))
        self.calc_spd.set(str(row.get("spd", "")))
        pattern = str(row.get("pattern", "待自动识别"))
        self.calc_pattern.set(pattern if pattern in {"待自动识别", *(p[0] for p in PATTERNS)} else "待自动识别")
        self.calc_note.set(str(row.get("note", "")))
        self.calc_target.set("紫")
        self.notebook.select(self.calc_tab)
        self._show_toast(f"已载入{source}记录：{name} Lv.{row.get('level', '')}。", kind="info")
        # 推算统一由“推算”按钮触发；载入后仅定位到下一步需要核对的位置。
        self._hide_calc_result_save_action()
        self._update_calc_readiness()
        if race in self.races:
            self.after_idle(self.calc_level_entry.focus_set)
        else:
            self.after_idle(self.calc_race_box.focus_set)
        return "break" if _event is not None else None

    def _delete_selected_observation(self) -> None:
        selected = self._selected_record()
        if selected is None:
            return
        source, index, row = selected
        if source != "实测":
            messagebox.showinfo(APP_TITLE, "内测样本用于验证公式，不能删除；只有“实测”记录可以删除。")
            return
        name = display_partner_name(row.get("name", "")) or "这条记录"
        if not messagebox.askyesno(APP_TITLE, f"删除“{name}”的这条保存记录吗？\n此操作不可撤销。"):
            return
        self.user_observations.pop(index)
        self.all_observations = [*SEED_OBSERVATIONS, *self.user_observations]
        save_user_observations(self.user_observations)
        # 删除的是一条面板实测；该伙伴若已进入本地扩展图鉴，会继续保留在“伙伴图鉴”。
        self._render_obs()

    # --------- 使用说明 ---------
    def _build_rules_tab(self) -> None:
        """卡片式使用说明。

        不再使用一整块纯文本；页面被分为“先看结论 / 如何使用 / 已验证规则 /
        数据状态”几张卡片，既更清楚，也方便以后继续补充实测。
        """
        outer = tk.Frame(self.rules_tab, background="#F3FAFF")
        outer.pack(fill="both", expand=True)

        canvas = tk.Canvas(outer, background="#F3FAFF", highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        body = tk.Frame(canvas, background="#F3FAFF")
        body_window = canvas.create_window((0, 0), window=body, anchor="nw")

        def sync_scroll(_event: object | None = None) -> None:
            canvas.configure(scrollregion=canvas.bbox("all"))
            try:
                canvas.itemconfigure(body_window, width=canvas.winfo_width())
            except tk.TclError:
                pass

        body.bind("<Configure>", sync_scroll)
        canvas.bind("<Configure>", sync_scroll)

        # 顶部信息区
        hero = tk.Frame(body, background="#DFF3FF", highlightbackground="#DFF3FF", highlightthickness=1)
        hero.pack(fill="x", padx=14, pady=(14, 9))
        tk.Label(
            hero, text="使用说明", background="#DFF3FF", foreground="#174766",
            font=("Microsoft YaHei UI", 17, "bold"), anchor="w",
        ).pack(fill="x", padx=16, pady=(13, 2))
        tk.Label(
            hero, text="内置图鉴截至 2024-07-12。内置伙伴可补充/修正本地资料，也可直接保存新的实测；图鉴外伙伴保存时可选择“图鉴＋实测”或“仅实测”。",
            background="#DFF3FF", foreground="#5F7D94", font=("Microsoft YaHei UI", 10),
            justify="left", anchor="w", wraplength=930,
        ).pack(fill="x", padx=16, pady=(0, 14))

        def card(title: str, text: str, *, accent: str = "#55B7E8", note: str | None = None) -> tk.Frame:
            shell = tk.Frame(body, background="#FFFFFF", highlightbackground="#DCEEF9", highlightthickness=1)
            shell.pack(fill="x", padx=14, pady=7)
            bar = tk.Frame(shell, background=accent, height=4)
            bar.pack(fill="x")
            tk.Label(
                shell, text=title, background="#FFFFFF", foreground="#153B58",
                font=("Microsoft YaHei UI", 12, "bold"), anchor="w",
            ).pack(fill="x", padx=15, pady=(12, 4))
            tk.Label(
                shell, text=text, background="#FFFFFF", foreground="#466B84",
                font=("Microsoft YaHei UI", 10), justify="left", anchor="w",
                wraplength=935,
            ).pack(fill="x", padx=15, pady=(0, 10))
            if note:
                note_box = tk.Frame(shell, background="#EFF8FE")
                note_box.pack(fill="x", padx=15, pady=(0, 13))
                tk.Label(
                    note_box, text=note, background="#EFF8FE", foreground="#55758D",
                    font=("Microsoft YaHei UI", 9), justify="left", anchor="w",
                    wraplength=900,
                ).pack(fill="x", padx=10, pady=8)
            return shell

        # 三个快速理解卡片
        quick = tk.Frame(body, background="#F3FAFF")
        quick.pack(fill="x", padx=14, pady=(4, 3))
        for col in range(3):
            quick.grid_columnconfigure(col, weight=1, uniform="quick")

        quick_items = [
            ("① 伙伴图鉴", "按名称或拼音首字母查找。红字伙伴已标记为稀有。"),
            ("② 成长推算", "点击推算后识别成长组合，并用第一候选差额核验等级与基础面板。"),
            ("③ 实测记录", "同一只伙伴跨等级时选择已有个体ID；另一只选择新建，系统自动生成拼音首字母编号。"),
        ]
        for index, (title, text) in enumerate(quick_items):
            tile = tk.Frame(quick, background="#FFFFFF", highlightbackground="#DCEEF9", highlightthickness=1)
            tile.grid(row=0, column=index, sticky="nsew", padx=(0 if index == 0 else 5, 0 if index == 2 else 5), pady=2)
            tk.Label(tile, text=title, background="#FFFFFF", foreground="#2E9BD7", font=("Microsoft YaHei UI", 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(11, 4))
            tk.Label(tile, text=text, background="#FFFFFF", foreground="#5F7D94", font=("Microsoft YaHei UI", 9), justify="left", anchor="w", wraplength=285).pack(fill="x", padx=12, pady=(0, 12))

        card(
            "成长组合：不是种族，是同种族个体的三维档位",
            "火、雷、水、羽等是种族，决定该种族能用哪一套成长表；成长组合描述这只伙伴在气血 H、攻击 P、速度 S 三项里分别处于高/中/低哪一档。\n例如 H- / P+ / S，表示血量偏低、攻击偏高、速度居中。",
            accent="#40B79A",
            note="在“成长推算”里，成长组合下拉框保留给你手动对照；填写完整基础面板后，点击“推算”会自动选中最符合的一项。",
        )

        card(
            "橙心 → 紫心：已验证的计算口径",
            "属性 = 向下取整（固定基础值 + 等级 × 种族成长 × 品质倍率）\n固定基础值：气血 100、攻击 40、速度 20。橙心倍率 1.000，紫心倍率 1.100。\n紫心放大的是“成长部分”，不放大固定基础值。",
            accent="#E7A74A",
            note="该规则已由鬼磷火②、赤炼蛇两组同一伙伴的橙心→紫心实测共同支持；进化前后成长组合保持不变。",
        )

        card(
            "名称、稀有与扩展图鉴",
            "名称支持汉字和拼音首字母，例如“赤炼蛇”或“cls”。用户扩展伙伴的首字母由程序按名称自动生成；编辑资料时无需填写。联想候选只显示纯名称，不显示“（长安）”“（子时）”等地点/时段备注；这些信息仍保留在图鉴场景里。\n原截图红字统一标记为“稀有伙伴”。",
            accent="#E56D6D",
            note="内置图鉴截至 2024-07-12，原始 catalog.json 不会被程序覆盖；对内置资料的修改会保存为本地补充。图鉴外的新伙伴保存时可选择写入本地扩展图鉴，或只留一条实测记录。用户扩展可编辑，也可删除；删除时可选择是否连同全部实测一起清除。",
        )


        card(
            "输入核验：用第一候选的差额判断数据是否填对",
            "完整填写等级、气血、攻击、速度后，程序会把真实面板与第一候选的预计面板逐项比较。差额接近 0 时显示“高度吻合”；差额较大时会标出待复核，并提示优先核对等级与偏差最大的属性。\n如果当前等级不匹配、而另一个等级能显著降低误差，程序会直接给出该等级建议。",
            accent="#6FA8DE",
            note="这项核验不修改你的输入，只做提示。它特别适合发现等级少填/多填一档，或血、攻、速其中一项抄错的情况。",
        )

        card(
            "四个品质均已固定",
            "紫心 1.1000、橙心 1.0000、蓝心 0.8500、绿心 0.7000。蓝心由小武士与楚焰鼠的连续内测定标；绿心由黄色小松鼠、金花鼠及金色腾云兽的有效内测定标。四个品质都会直接参与推算、自动识别与实测校验。",
            accent="#5F7D94",
        )

        tk.Label(
            body, text="提示：遇到种族未确认的新伙伴，可以先保存为实测；若希望后续通过图鉴检索，在保存提示中选择“是”，即可同时加入本地扩展图鉴。之后可双击图鉴或从实测记录载入、补选种族，再做成长识别和紫心推算。",
            background="#F3FAFF", foreground="#5F7D94", font=("Microsoft YaHei UI", 9),
            anchor="w", justify="left", wraplength=860,
        ).pack(fill="x", padx=18, pady=(8, 16))

        def wheel(event: tk.Event) -> str:
            # Windows 下 event.delta 有效；保持页面说明可滚动。
            if event.delta:
                canvas.yview_scroll(int(-event.delta / 120), "units")
            return "break"

        canvas.bind("<Enter>", lambda _event: canvas.bind_all("<MouseWheel>", wheel))
        canvas.bind("<Leave>", lambda _event: canvas.unbind_all("<MouseWheel>"))


def _center_main_window(root: tk.Tk, width: int = 1152, height: int = 864) -> None:
    """以不遮挡任务栏的可用尺寸启动；大屏仍优先使用 1152×864。"""
    root.update_idletasks()
    screen_width = root.winfo_screenwidth()
    screen_height = root.winfo_screenheight()

    # Windows 标题栏、菜单栏和任务栏会额外占用高度。预留 80 px 后，
    # 1366×768 的笔记本会以约 1152×688 启动，而非强行超出屏幕。
    usable_width = max(820, screen_width - 48)
    usable_height = max(520, screen_height - 80)
    actual_width = min(width, usable_width)
    actual_height = min(height, usable_height)
    x = max(0, (screen_width - actual_width) // 2)
    y = max(0, (screen_height - actual_height) // 2)
    root.geometry(f"{actual_width}x{actual_height}+{x}+{y}")


def run_app() -> None:
    print(f"[幻唐志·小伙伴助手] 已加载：{BUILD_ID}")
    root = tk.Tk()
    _apply_developer_window_icon(root)
    root.title(f"{APP_TITLE} · {RELEASE_VERSION}")
    # 最小尺寸同样按当前屏幕约束；原固定 1024×720 会让 768 高度笔记本
    # 无法缩到可见范围内。
    screen_width = root.winfo_screenwidth()
    screen_height = root.winfo_screenheight()
    root.minsize(
        min(1024, max(820, screen_width - 80)),
        min(720, max(520, screen_height - 120)),
    )
    try:
        root.option_add("*tearOff", False)
    except tk.TclError:
        pass
    PartnerAssistantApp(root)
    _center_main_window(root)
    root.mainloop()
