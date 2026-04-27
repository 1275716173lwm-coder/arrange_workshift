from __future__ import annotations

"""用于导入数据、调整参数和查看结果的 Streamlit 前端。"""

import calendar
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from data_loader import (
    POSTS,
    build_history_template,
    build_leave_template,
    build_people_template,
    detect_special_dates,
    load_history_excel,
    load_leave_excel,
    load_people_excel,
    month_dates,
    workbook_bytes,
)
from scheduler_service import default_weights, generate_schedule_package


def _apply_theme() -> None:
    """设计streamlit页面"""
    st.markdown(
        """
        <style>
        .stApp {
            background:
                radial-gradient(circle at top left, rgba(14,165,233,0.14), transparent 28%),
                radial-gradient(circle at top right, rgba(245,158,11,0.16), transparent 24%),
                linear-gradient(180deg, #f7fbff 0%, #eef4f8 100%);
        }
        section[data-testid="stSidebar"] {
            background: linear-gradient(180deg, #0f172a 0%, #172554 55%, #1e3a8a 100%);
            border-right: 1px solid rgba(255,255,255,0.08);
        }
        section[data-testid="stSidebar"] * {
            color: #e5eefb;
        }
        section[data-testid="stSidebar"] .stRadio > label {
            font-size: 1.05em;
            font-weight: 700;
            letter-spacing: 0.04em;
            text-transform: uppercase;
            color: #bfdbfe;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] {
            gap: 0.55rem;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] > label {
            background: rgba(255,255,255,0.08);
            border: 1px solid rgba(191,219,254,0.16);
            border-radius: 16px;
            padding: 0.75rem 0.9rem;
            transition: all 0.18s ease;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] > label:hover {
            background: rgba(125,211,252,0.12);
            border-color: rgba(125,211,252,0.42);
            transform: translateX(2px);
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) {
            background: linear-gradient(135deg, rgba(56,189,248,0.34), rgba(251,191,36,0.28));
            border-color: rgba(255,255,255,0.32);
            box-shadow: 0 10px 22px rgba(15,23,42,0.28);
        }
        # .sidebar-brand {
        #     background: rgba(255,255,255,0.08);
        #     border: 1px solid rgba(191,219,254,0.16);
        #     border-radius: 20px;      
        #     padding: 1rem 1rem 0.9rem 1rem;  
        #     margin-bottom: 1rem;
        # }
        .sidebar-brand h3 {
            margin: 0 0 0.35rem 0;
            color: #f8fafc;
            font-size: 1.5rem;
        }
        .sidebar-brand p {
            margin: 0;
            color: #cbd5e1;
            font-size: 0.88rem;
            line-height: 1.45;
        }
        .calendar-grid {
            display: grid;
            grid-template-columns: repeat(7, minmax(0, 1fr));
            gap: 0.55rem;
            margin-top: 0.9rem;
        }
        .calendar-head {
            text-align: center;
            font-size: 0.82rem;
            font-weight: 700;
            color: #475569;
            padding-bottom: 0.15rem;
        }
        .calendar-cell {
            min-height: 86px;
            border-radius: 18px;
            padding: 0.7rem 0.75rem;
            background: rgba(255,255,255,0.86);
            border: 1px solid rgba(148,163,184,0.20);
            box-shadow: 0 10px 24px rgba(148,163,184,0.10);
        }
        .calendar-cell.empty {
            background: rgba(226,232,240,0.33);
            border-style: dashed;
            box-shadow: none;
        }
        .calendar-cell.weekend {
            background: linear-gradient(180deg, #fff7ed 0%, #ffedd5 100%);
            border-color: rgba(251,146,60,0.30);
        }
        .calendar-cell.holiday {
            background: linear-gradient(180deg, #eff6ff 0%, #dbeafe 100%);
            border-color: rgba(59,130,246,0.30);
        }
        .calendar-cell.special {
            outline: 2px solid rgba(239,68,68,0.40);
            outline-offset: -2px;
        }
        .calendar-day {
            font-size: 1.15rem;
            font-weight: 800;
            color: #0f172a;
            margin-bottom: 0.25rem;
        }
        .calendar-date {
            font-size: 0.74rem;
            color: #64748b;
            margin-bottom: 0.4rem;
        }
        .calendar-tags {
            display: flex;
            flex-wrap: wrap;
            gap: 0.3rem;
        }
        .calendar-tag {
            display: inline-flex;
            align-items: center;
            border-radius: 999px;
            padding: 0.12rem 0.46rem;
            font-size: 0.72rem;
            font-weight: 700;
        }
        .tag-weekend {
            background: #ffedd5;
            color: #c2410c;
        }
        .tag-holiday {
            background: #dbeafe;
            color: #1d4ed8;
        }
        .tag-fixed {
            background: #fee2e2;
            color: #b91c1c;
        }
        .calendar-legend {
            display: flex;
            gap: 0.6rem;
            flex-wrap: wrap;
            margin-top: 0.8rem;
        }
        .calendar-legend span {
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
            padding: 0.3rem 0.65rem;
            border-radius: 999px;
            background: rgba(255,255,255,0.75);
            border: 1px solid rgba(148,163,184,0.18);
            font-size: 0.78rem;
            color: #334155;
        }
        .calendar-legend i {
            width: 10px;
            height: 10px;
            border-radius: 999px;
            display: inline-block;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_quick_date_picker() -> None:
    """渲染月历，并与固定排班编辑区保持联动。"""
    year = int(st.session_state.year)
    month = int(st.session_state.month)
    special_dates = set(st.session_state.special_dates)
    fixed_days = {item["date"] for item in st.session_state.fixed_assignments}
    weeks = calendar.Calendar(firstweekday=0).monthdatescalendar(year, month)
    st.subheader("快速选择日期")
    st.caption("点击日期后，下面固定值班中的日期会自动切换到该天；你也可以继续手动修改。")

    current_value = st.session_state.get("selected_calendar_date")
    for week_index, week in enumerate(weeks):
        columns = st.columns(7)
        for day_index, day in enumerate(week):
            with columns[day_index]:
                if day.month != month:
                    st.markdown("&nbsp;", unsafe_allow_html=True)
                    continue

                date_str = str(day)
                labels = [str(day.day)]
                if date_str in special_dates:
                    labels.append("休")
                if date_str in fixed_days:
                    labels.append("固")

                if st.button(
                    " ".join(labels),
                    key=f"calendar_pick_{week_index}_{day_index}",
                    use_container_width=True,
                    type="primary" if date_str == current_value else "secondary",
                ):
                    st.session_state.selected_calendar_date = date_str
                    st.session_state.sync_fixed_date = True
                    st.rerun()


def _init_state() -> None:
    """初始化 session state，确保各页面共享统一默认值。"""
    today = datetime.today()
    defaults = {
        "people_data": None,
        "history_data": {},
        "leave_map": {},
        "fixed_assignments": [],
        "weights": default_weights(),
        "strict_mode": False,
        "year": today.year,
        "month": today.month,
        "special_dates": detect_special_dates(month_dates(today.year, today.month)),
        "selected_calendar_date": str(today.date()),
        "sync_fixed_date": False,
        "result": None,
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def _load_builtin_people() -> None:
    """在用户需要本地示例数据时，加载自带的 `teams.xlsx`。"""
    local_file = Path("teams.xlsx")
    if local_file.exists():
        st.session_state.people_data = load_people_excel(local_file)
        st.success("已从当前目录加载 `teams.xlsx`。")
    else:
        st.warning("当前目录未找到 `teams.xlsx`。")


def _render_template_downloads() -> None:
    """提供人员、历史和请假数据的 Excel 模板下载。"""
    col1, col2, col3 = st.columns(3)
    col1.download_button(
        "下载人员模板",
        data=workbook_bytes(build_people_template()),
        file_name="人员台账模板.xlsx",
    )
    col2.download_button(
        "下载历史模板",
        data=workbook_bytes(build_history_template()),
        file_name="历史数据模板.xlsx",
    )
    col3.download_button(
        "下载请假模板",
        data=workbook_bytes({"leave": build_leave_template()}),
        file_name="请假模板.xlsx",
    )


def _render_period_selector() -> None:
    """选择排班月份，并在月份变化时重置相关派生状态。"""
    previous_year = int(st.session_state.year)
    previous_month = int(st.session_state.month)

    c1, c2 = st.columns(2)
    selected_year = c1.number_input("年份", min_value=2024, max_value=2035, value=previous_year)
    selected_month = c2.selectbox("月份", list(range(1, 13)), index=previous_month - 1)

    selected_year = int(selected_year)
    selected_month = int(selected_month)
    month_changed = (selected_year, selected_month) != (previous_year, previous_month)

    st.session_state.year = selected_year
    st.session_state.month = selected_month

    if month_changed:
        current_dates = month_dates(selected_year, selected_month)
        st.session_state.special_dates = detect_special_dates(current_dates)
        st.session_state.selected_calendar_date = str(current_dates[0])
        st.session_state.sync_fixed_date = True


def _render_import_page() -> None:
    """收集执行排班前所需的全部外部输入。"""
    st.header("数据导入")
    st.subheader("排班月份")
    _render_period_selector()
    st.caption("建议先选择本次排班的年份和月份，再导入历史结果、请假和固定值班。")
    _render_template_downloads()

    col1, col2 = st.columns([2, 1])
    with col1:
        people_file = st.file_uploader("上传人员 Excel", type=["xlsx"], key="people_file")
    with col2:
        st.write("")
        st.write("")
        if st.button("加载当前目录 teams.xlsx", use_container_width=True):
            _load_builtin_people()

    if people_file is not None:
        st.session_state.people_data = load_people_excel(people_file)

    history_file = st.file_uploader("上传历史数据 Excel", type=["xlsx"], key="history_file")
    st.caption("可直接上传上个月的排班结果文件，例如 `2025-05-排班结果.xlsx`。系统会读取其中“人员统计”sheet 的“年度累计值班次数”和“大队统计”sheet 的“年度累计主班次数”，再与本月排班统计叠加后写入本次导出的最新排班结果。")
    if history_file is not None:
        st.session_state.history_data = load_history_excel(history_file)

    leave_file = st.file_uploader("上传请假 Excel", type=["xlsx"], key="leave_file")
    if leave_file is not None:
        st.session_state.leave_map = load_leave_excel(leave_file)

    people_data = st.session_state.people_data
    if not people_data:
        st.info("先导入人员台账，后续页面才会启用。")
        return

    history_summary = st.session_state.history_data.get("history_summary")
    if history_summary and history_summary.get("source_file"):
        st.success(
            f"已读取历史结果：{history_summary['source_file']}。"
            f" 人员年度累计 {history_summary['person_count_rows']} 条，"
            f" 大队年度累计 {history_summary['dq_count_rows']} 条，"
            f" 最近主班历史 {history_summary['recent_main_rows']} 条。"
        )

    st.subheader("人员预览")
    st.dataframe(people_data["people_df"], use_container_width=True)

    _render_quick_date_picker()
    st.subheader("固定值班")
    date_options = [str(day) for day in month_dates(st.session_state.year, st.session_state.month)]
    if st.session_state.selected_calendar_date not in date_options:
        st.session_state.selected_calendar_date = date_options[0]
    if "fixed_date" not in st.session_state or st.session_state.sync_fixed_date:
        st.session_state.fixed_date = st.session_state.selected_calendar_date
        st.session_state.sync_fixed_date = False
    people_options = people_data["all_people"]
    post_options = POSTS

    c1, c2, c3 = st.columns(3)
    selected_date = c1.selectbox(
        "日期",
        date_options,
        key="fixed_date",
    )
    selected_post = c2.selectbox("岗位", post_options, key="fixed_post")
    selected_person = c3.selectbox("人员", people_options, key="fixed_person")
    st.session_state.selected_calendar_date = selected_date

    if st.button("添加固定值班"):
        item = {"date": selected_date, "post": selected_post, "person": selected_person}
        if item not in st.session_state.fixed_assignments:
            st.session_state.fixed_assignments.append(item)

    if st.button("删除所有固定值班", type="secondary", use_container_width=True):
        st.session_state.fixed_assignments = []

    new_fixed = []
    for idx, item in enumerate(st.session_state.fixed_assignments):
        left, right = st.columns([5, 1])
        left.write(f"{item['date']} | {item['post']} | {item['person']}")
        if right.button("删除", key=f"del_fixed_{idx}"):
            continue
        new_fixed.append(item)
    st.session_state.fixed_assignments = new_fixed


def _render_parameter_page() -> None:
    """提供特殊日期设置和求解权重调节入口。"""
    st.header("参数设置")

    current_dates = month_dates(st.session_state.year, st.session_state.month)
    current_special = detect_special_dates(current_dates)
    default_special = [day for day in map(str, current_dates) if day in st.session_state.special_dates or day in current_special]
    st.session_state.special_dates = set(
        st.multiselect("周末/节假日日期", [str(day) for day in current_dates], default=default_special)
    )

    st.session_state.strict_mode = st.toggle("严格模式", value=st.session_state.strict_mode)
    st.caption("严格模式下只使用硬约束求解；关闭后，系统会在无解时自动放松部分高阶轮转规则并提示。")

    st.subheader("权重调节")
    labels = {
        "rotation": "大队轮转稳定",
        "dq_balance": "大队均衡",
        "annual_fairness": "年度公平",
        "person_balance": "人员均衡",
        "person_gap": "人员间隔",
        "correction": "自动纠偏",
    }
    for key, label in labels.items():
        st.session_state.weights[key] = st.slider(label, 0, 2000, int(st.session_state.weights[key]), step=20)


def _render_generation_page() -> None:
    """执行排班流程，并向用户展示求解反馈。"""
    st.header("排班生成")
    if not st.session_state.people_data:
        st.info("请先完成数据导入。")
        return

    st.write(f"当前排班周期：`{st.session_state.year}-{st.session_state.month:02d}`")
    if st.session_state.fixed_assignments:
        st.write(f"已设置固定值班 {len(st.session_state.fixed_assignments)} 条。")

    if st.button("生成排班", type="primary", use_container_width=True):
        with st.spinner("正在求解并生成解释、统计与导出文件..."):
            st.session_state.result = generate_schedule_package(
                st.session_state.people_data,
                year=int(st.session_state.year),
                month=int(st.session_state.month),
                history_data=st.session_state.history_data,
                leave_map=st.session_state.leave_map,
                fixed_assignments=st.session_state.fixed_assignments,
                special_dates=st.session_state.special_dates,
                weights=st.session_state.weights,
                strict_mode=st.session_state.strict_mode,
            )

    result = st.session_state.result
    if not result:
        return
    if result["status"] == "error":
        for error in result["errors"]:
            st.error(error)
        return
    if result["status"] != "ok":
        st.error(result.get("reason", "排班失败"))
        for item in result.get("attempt_failures", []):
            st.caption(item)
        return

    st.success("排班已生成。")
    c1, c2, c3 = st.columns(3)
    c1.metric("求解状态", result["solver_status"])
    c2.metric("求解阶段", result["solver_profile"])
    c3.metric("轮转评分", result["rotation_analysis"]["score"])

    if result["relaxed_rules"]:
        st.warning("本次为避免无解，系统放松了以下规则：" + "、".join(result["relaxed_rules"]))
    else:
        st.info("本次求解未放松规则。")


def _render_schedule_page() -> None:
    """展示生成后的排班结果，并支持按人员或大队筛选。"""
    st.header("排班展示")
    result = st.session_state.result
    if not result or result.get("status") != "ok":
        st.info("先生成排班结果。")
        return

    df = result["schedule_df"].copy()
    person_filter = st.selectbox("按人员筛选", ["全部"] + sorted(st.session_state.people_data["all_people"]))
    dq_filter = st.selectbox("按大队筛选", ["全部"] + st.session_state.people_data["dq_list"])

    if person_filter != "全部":
        mask = pd.Series(False, index=df.index)
        for post in POSTS + ["机队总负责"]:
            if post in df.columns:
                mask = mask | (df[post] == person_filter)
        df = df[mask]

    if dq_filter != "全部":
        mask = (df["双流主班大队"] == dq_filter) | (df["天府主班大队"] == dq_filter)
        df = df[mask]

    def style_rows(row: pd.Series) -> list[str]:
        color = "background-color: #fee2e2" if row.get("违规提示") else ""
        return [color for _ in row]

    styled = df.style.apply(style_rows, axis=1)
    st.dataframe(styled, use_container_width=True)


def _render_analysis_page() -> None:
    """展示当前结果对应的人员和大队统计信息。"""
    st.header("轮转分析")
    result = st.session_state.result
    if not result or result.get("status") != "ok":
        st.info("先生成排班结果。")
        return

    st.subheader("人员月度、年度排班统计")
    st.dataframe(result["person_stats_df"], use_container_width=True, hide_index=True)

    st.subheader("大队月度、年度排班统计")
    st.dataframe(result["dq_stats_df"], use_container_width=True, hide_index=True)


def _render_explanation_page() -> None:
    """预览排班解释内容，并提供最终结果文件下载。"""
    st.header("导出文件")
    result = st.session_state.result
    if not result or result.get("status") != "ok":
        st.info("先生成排班结果。")
        return

    explanations = result["explanations"]
    selected_date = st.selectbox("选择日期查看解释", sorted(explanations["日期"].unique()))
    st.dataframe(
        explanations[explanations["日期"] == selected_date][["岗位", "人员", "解释"]],
        use_container_width=True,
    )

    st.download_button(
        "下载 Excel 排班结果",
        data=result["workbook_bytes"],
        file_name=f"{st.session_state.year}-{st.session_state.month:02d}-排班结果.xlsx",
    )


def main() -> None:
    """启动 Streamlit 应用，并处理侧边栏页面切换。"""
    st.set_page_config(page_title="排班系统", layout="wide")
    _init_state()
    _apply_theme()

    st.title("排班系统")
   

    st.sidebar.markdown(
        """
        <div class="sidebar-brand">
            <h3>排班系统V1.0</h3>
            
        </div>
        """,
        unsafe_allow_html=True,
    )

    page = st.sidebar.radio(
        "页面导航",
        ["数据导入", "参数设置", "排班生成", "排班展示", "轮转分析", "导出文件"],
    )

    if page == "数据导入":
        _render_import_page()
    elif page == "参数设置":
        _render_parameter_page()
    elif page == "排班生成":
        _render_generation_page()
    elif page == "排班展示":
        _render_schedule_page()
    elif page == "轮转分析":
        _render_analysis_page()
    else:
        _render_explanation_page()


if __name__ == "__main__":
    main()
