"""基于本地数据库服务的简易 Tkinter 请假管理工具。"""

import tkinter as tk
from tkinter import ttk, messagebox
from services.db import init_db, load_leave, add_leave, delete_leave


class LeaveUI:
    """用于新增、查看和删除请假记录的桌面界面。"""

    def __init__(self, root):
        """构建窗口布局并绑定事件处理逻辑。"""
        self.root = root
        self.root.title("请假管理")
        self.root.geometry("520x420")

        # =========================
        # 输入区
        # =========================
        frame_top = tk.Frame(root)
        frame_top.pack(pady=10)

        tk.Label(frame_top, text="姓名").grid(row=0, column=0)
        self.name_entry = tk.Entry(frame_top, width=15)
        self.name_entry.grid(row=0, column=1, padx=5)

        tk.Label(frame_top, text="日期").grid(row=0, column=2)
        self.date_entry = tk.Entry(frame_top, width=15)
        self.date_entry.grid(row=0, column=3, padx=5)
        self.date_entry.insert(0, "2026-05-01")

        tk.Button(frame_top, text="添加请假", command=self.add_leave).grid(row=0, column=4, padx=10)

        # =========================
        # 列表
        # =========================
        self.tree = ttk.Treeview(
            root,
            columns=("name", "date"),
            show="headings",
            selectmode="browse"
        )
        self.tree.heading("name", text="姓名")
        self.tree.heading("date", text="日期")
        self.tree.pack(fill=tk.BOTH, expand=True, pady=10)

        # 双击删除
        self.tree.bind("<Double-1>", self.delete_by_double_click)

        # =========================
        # 按钮区
        # =========================
        frame_bottom = tk.Frame(root)
        frame_bottom.pack(pady=10)

        tk.Button(frame_bottom, text="删除选中", command=self.delete_selected)\
            .pack(side=tk.LEFT, padx=10)

        tk.Button(frame_bottom, text="刷新", command=self.refresh)\
            .pack(side=tk.LEFT, padx=10)

        self.refresh()

    # =========================
    # 刷新列表
    # =========================
    def refresh(self):
        """从数据库重新加载请假记录到列表中。"""
        for i in self.tree.get_children():
            self.tree.delete(i)

        data = load_leave()

        for name, date in data:
            self.tree.insert("", "end", values=(name, date))

    # =========================
    # 添加请假
    # =========================
    def add_leave(self):
        """在完成基础非空校验后新增一条请假记录。"""
        name = self.name_entry.get().strip()
        date = self.date_entry.get().strip()

        if not name or not date:
            messagebox.showwarning("提示", "请输入姓名和日期")
            return

        ok = add_leave(name, date)

        if not ok:
            messagebox.showwarning("提示", "该请假已存在")
        else:
            self.refresh()

    # =========================
    # 删除选中
    # =========================
    def delete_selected(self):
        """删除当前选中的请假记录。"""
        selected = self.tree.selection()

        if not selected:
            messagebox.showwarning("提示", "请选择要删除的记录")
            return

        for item in selected:
            values = self.tree.item(item, "values")

            if not values:
                continue

            name, date = values
            delete_leave(name, date)

        self.refresh()

    # =========================
    # 双击删除
    # =========================
    def delete_by_double_click(self, event):
        """支持在列表中通过双击直接删除记录。"""
        item = self.tree.identify_row(event.y)

        if not item:
            return

        name, date = self.tree.item(item, "values")

        delete_leave(name, date)
        self.refresh()


if __name__ == "__main__":
    init_db()

    root = tk.Tk()
    app = LeaveUI(root)
    root.mainloop()
