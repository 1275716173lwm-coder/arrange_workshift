from __future__ import annotations

"""负责校验输入、调用求解器并生成分析结果的服务层。"""

from collections import Counter, defaultdict
from datetime import date, datetime
from io import BytesIO
from typing import Any

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill

from data_loader import POSTS, build_calendar_frame, detect_special_dates, month_dates
from solver import solve_schedule


ROLE_COLORS = {
    "双流主班": "FDE68A",
    "双流副班(空勤)": "BFDBFE",
    "双流副班(地勤)": "C7D2FE",
    "天府主班": "A7F3D0",
    "天府副班": "FBCFE8",
    "机队总负责": "F9A8D4",
}


def default_weights() -> dict[str, int]:
    """返回 CP-SAT 模型使用的默认目标权重。"""
    return {
        "rotation": 1200,
        "dq_balance": 180,
        "annual_fairness": 140,
        "person_balance": 120,
        "person_gap": 160,
        "correction": 100,
    }


def validate_inputs(
    people_data: dict[str, Any],
    year: int,
    month: int,
    *,
    leave_map: dict[str, set[str]] | None,
    fixed_assignments: list[dict[str, str]] | None,
    special_dates: set[str] | None,
) -> list[str]:
    """在调用求解器前检查导入数据是否存在冲突。"""
    errors: list[str] = []
    calendar_dates = {str(day) for day in month_dates(year, month)}
    special_dates = special_dates or detect_special_dates(month_dates(year, month))
    fixed_assignments = fixed_assignments or []
    leave_map = leave_map or {}

    people = set(people_data["all_people"])
    air_people = {name for name, record in people_data["records"].items() if record.category == "air"}
    ground_people = {name for name, record in people_data["records"].items() if record.category == "ground"}
    person_allowed_posts = people_data.get("person_allowed_posts", {})

    fixed_lookup = {(item["date"], item["post"]): item["person"] for item in fixed_assignments}
    fixed_by_day: dict[str, dict[str, str]] = defaultdict(dict)
    for item in fixed_assignments:
        fixed_by_day[item["date"]][item["post"]] = item["person"]

    for day, names in leave_map.items():
        if day not in calendar_dates:
            errors.append(f"{day} 不在当前月份内，请假数据无效。")
        for name in names:
            if name not in people:
                errors.append(f"请假人员 {name} 不存在于人员台账中。")

    for item in fixed_assignments:
        day = item["date"]
        post = item["post"]
        person = item["person"]
        if day not in calendar_dates:
            errors.append(f"固定排班日期 {day} 不在当前月份内。")
        if post not in POSTS:
            errors.append(f"{day} 的岗位 {post} 不受支持。")
        if person not in people:
            errors.append(f"{day} {post} 指定人员 {person} 不存在。")
            continue
        if day in (leave_map or {}) and person in leave_map[day]:
            errors.append(f"{day} {post} 指定人员 {person} 当天请假。")
        allowed_posts = person_allowed_posts.get(person, set())
        if allowed_posts and post not in allowed_posts:
            errors.append(f"{day} {post} 指定人员 {person} 不具备该岗位资格。")
        if post in {"双流主班", "双流副班(空勤)", "天府主班"} and person not in air_people:
            errors.append(f"{day} {post} 需要空勤人员，{person} 不符合资格。")
        if post in {"双流副班(地勤)", "天府副班"} and person not in ground_people:
            errors.append(f"{day} {post} 需要地勤人员，{person} 不符合资格。")

    air_posts = ("双流主班", "双流副班(空勤)", "天府主班")
    for day, day_assignments in fixed_by_day.items():
        fixed_air_dqs = {
            post: people_data["person_to_dq"].get(person, "")
            for post, person in day_assignments.items()
            if post in air_posts
        }
        dq_values = [dq for dq in fixed_air_dqs.values() if dq]
        if len(dq_values) != len(set(dq_values)):
            if day in special_dates:
                errors.append(f"{day} 周末/节假日三空勤岗位须分属不同大队，当前固定值班存在冲突。")
            else:
                errors.append(f"{day} 工作日三空勤岗位须分属不同大队，当前固定值班存在冲突。")

        ground_person = day_assignments.get("双流副班(地勤)")
        tf_main_person = day_assignments.get("天府主班")
        if ground_person and tf_main_person:
            ground_dq = people_data["person_to_dq"].get(ground_person, "")
            tf_main_dq = people_data["person_to_dq"].get(tf_main_person, "")
            if ground_dq and tf_main_dq and ground_dq != tf_main_dq:
                if day in special_dates:
                    errors.append(f"{day} 周末/节假日双流副班(地勤)须与天府主班属于同一大队，当前固定值班存在冲突。")
                else:
                    errors.append(f"{day} 工作日双流副班(地勤)须与天府主班属于同一大队，当前固定值班存在冲突。")

        tf_deputy_person = day_assignments.get("天府副班")
        sl_main_person = day_assignments.get("双流主班")
        if day in special_dates and tf_deputy_person and sl_main_person:
            tf_deputy_dq = people_data["person_to_dq"].get(tf_deputy_person, "")
            sl_main_dq = people_data["person_to_dq"].get(sl_main_person, "")
            if tf_deputy_dq and sl_main_dq and tf_deputy_dq != sl_main_dq:
                errors.append(f"{day} 周末/节假日天府副班须与双流主班属于同一大队，当前固定值班存在冲突。")

    for day in sorted(special_dates):
        if (day, "双流主班") not in fixed_lookup:
            errors.append(f"{day} 是周末/节假日，必须人工指定“双流主班”。")

    return errors


def generate_schedule_package(
    people_data: dict[str, Any],
    *,
    year: int,
    month: int,
    history_data: dict[str, Any] | None = None,
    leave_map: dict[str, set[str]] | None = None,
    fixed_assignments: list[dict[str, str]] | None = None,
    special_dates: set[str] | None = None,
    weights: dict[str, int] | None = None,
    strict_mode: bool = False,
    solver_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """执行完整排班流程，并打包所有派生产出。"""
    history_data = history_data or {}
    leave_map = leave_map or {}
    fixed_assignments = fixed_assignments or []
    dates = month_dates(year, month)
    special_dates = special_dates or detect_special_dates(dates)
    weights = weights or default_weights()
    solver_options = solver_options or {}

    errors = validate_inputs(
        people_data,
        year,
        month,
        leave_map=leave_map,
        fixed_assignments=fixed_assignments,
        special_dates=special_dates,
    )
    if errors:
        return {"status": "error", "errors": errors}

    # `problem` 保存求解器构建约束所需的业务数据。
    problem = {
        "year": year,
        "month": month,
        "dates": [str(day) for day in dates],
        "special_dates": special_dates,
        "all_people": people_data["all_people"],
        "auto_people": people_data["auto_people"],
        "auto_air": people_data["auto_air"],
        "auto_ground": people_data["auto_ground"],
        "person_to_dq": people_data["person_to_dq"],
        "person_allowed_posts": people_data.get("person_allowed_posts", {}),
        "dq_list": people_data["dq_list"],
        "records": people_data["records"],
        "leaders_by_dq": people_data["leaders_by_dq"],
        "leader_pool": people_data["leader_pool"],
        "leave_map": leave_map,
        "fixed_assignments": fixed_assignments,
        "annual_person_counts": history_data.get("annual_person_counts", {}),
        "annual_dq_main_counts": history_data.get("annual_dq_main_counts", {}),
        "annual_leader_counts": history_data.get("annual_leader_counts", {}),
        "recent_main_history": history_data.get("recent_main_history", []),
    }
    # `config` 保存影响搜索策略和惩罚项的调节参数。
    config = {
        "weights": weights,
        "strict_mode": strict_mode,
        "max_time_seconds": solver_options.get("max_time_seconds", 40),
        "num_workers": solver_options.get("num_workers", 8),
        "relative_gap_limit": solver_options.get("relative_gap_limit", 0.01),
    }

    solved = solve_schedule(problem, config)
    if solved["status"] != "ok":
        return solved

    schedule_df, fleet_meta = assign_fleet_leader(solved["schedule"], problem)
    violation_df = detect_day_level_violations(schedule_df, problem)
    person_stats_df, dq_stats_df = build_statistics(schedule_df, problem, fleet_meta)
    rotation_analysis = analyze_rotation(schedule_df, problem, solved["meta"])
    explanations = build_explanations(schedule_df, problem, solved, fleet_meta)
    workbook = export_schedule_workbook(
        schedule_df,
        person_stats_df,
        dq_stats_df,
        rotation_analysis["summary_df"],
        explanations,
    )

    return {
        "status": "ok",
        "schedule_df": schedule_df.merge(violation_df, on="日期", how="left"),
        "person_stats_df": person_stats_df,
        "dq_stats_df": dq_stats_df,
        "rotation_analysis": rotation_analysis,
        "explanations": explanations,
        "workbook_bytes": workbook,
        "relaxed_rules": solved["relaxed_rules"],
        "solver_profile": solved["profile"],
        "solver_status": solved["solver_status"],
        "objective_value": solved["objective_value"],
        "attempt_failures": solved.get("attempt_failures", []),
        "soft_violations": solved["meta"]["soft_violations"],
        "fleet_meta": fleet_meta,
    }


def assign_fleet_leader(schedule: dict[str, dict[str, str]], problem: dict[str, Any]) -> tuple[pd.DataFrame, dict[str, Any]]:
    """为每天补充机队总负责人，并记录其选取原因。"""
    leader_counts = Counter(problem.get("annual_leader_counts", {}))
    leaders_by_dq = problem["leaders_by_dq"]
    leader_pool = set(problem["leader_pool"])
    p2dq = problem["person_to_dq"]

    rows = []
    reasons: dict[str, str] = {}
    last_fleet_leader = None

    for day in sorted(schedule):
        row = {"日期": day, **schedule[day]}
        sl_main = row["双流主班"]
        dq = p2dq.get(sl_main, "")

        if sl_main in leader_pool:
            chosen = sl_main
            reason = f"双流主班 {sl_main} 本身属于大队长/副大队长，按规则直接担任机队总负责。"
        else:
            candidates = leaders_by_dq.get(dq, []) or list(leader_pool)
            ranked = sorted(
                candidates,
                key=lambda name: (
                    leader_counts.get(name, 0),
                    1 if name == last_fleet_leader else 0,
                    name,
                ),
            )
            chosen = ranked[0] if ranked else ""
            reason = (
                f"双流主班所属 {dq} 需要安排机队总负责；"
                f"从该大队领导中优先选择年度次数最少且避免连续担任的人选，最终选定 {chosen}。"
            )

        row["机队总负责"] = chosen
        row["双流主班大队"] = dq
        row["天府主班大队"] = p2dq.get(row["天府主班"], "")
        rows.append(row)

        if chosen:
            reasons[day] = reason
            leader_counts[chosen] += 1
            last_fleet_leader = chosen

    df = pd.DataFrame(rows)
    calendar_df = build_calendar_frame(int(df["日期"].iloc[0][:4]), int(df["日期"].iloc[0][5:7]))
    df = calendar_df.merge(df, on="日期", how="left")
    df["是否周末/节假日"] = df["是否周末/节假日"].map(lambda value: "是" if bool(value) else "否")
    ordered_cols = [
        "日期",
        "星期",
        "是否周末/节假日",
        "双流主班",
        "双流副班(空勤)",
        "双流副班(地勤)",
        "天府主班",
    ]
    if "天府副班" in df.columns:
        ordered_cols.append("天府副班")
    ordered_cols += ["机队总负责", "双流主班大队", "天府主班大队"]
    df = df[ordered_cols]

    return df, {"leader_reasons": reasons, "leader_counts": dict(leader_counts)}


def detect_day_level_violations(schedule_df: pd.DataFrame, problem: dict[str, Any]) -> pd.DataFrame:
    """对生成结果做二次检查，并输出按天汇总的告警信息。"""
    p2dq = problem["person_to_dq"]
    rows = []
    duty_history: dict[str, list[str]] = defaultdict(list)

    for _, row in schedule_df.sort_values("日期").iterrows():
        issues: list[str] = []
        day = row["日期"]
        is_special = row["是否周末/节假日"] == "是"

        if not is_special:
            air_dqs = [
                p2dq.get(row["双流主班"], ""),
                p2dq.get(row["双流副班(空勤)"], ""),
                p2dq.get(row["天府主班"], ""),
            ]
            if len(set(air_dqs)) != 3:
                issues.append("工作日三空勤岗位未满足不同大队。")
            if p2dq.get(row["双流副班(地勤)"], "") != p2dq.get(row["天府主班"], ""):
                issues.append("工作日地勤未绑定天府主班大队。")
        else:
            air_dqs = [
                p2dq.get(row["双流主班"], ""),
                p2dq.get(row["双流副班(空勤)"], ""),
                p2dq.get(row["天府主班"], ""),
            ]
            if len(set(air_dqs)) != 3:
                issues.append("周末/节假日三空勤岗位未满足不同大队。")
            if p2dq.get(row["双流副班(地勤)"], "") != p2dq.get(row["天府主班"], ""):
                issues.append("周末/节假日双流副班(地勤)未绑定天府主班大队。")
            if "天府副班" in row and pd.notna(row["天府副班"]):
                if p2dq.get(row["天府副班"], "") != p2dq.get(row["双流主班"], ""):
                    issues.append("周末/节假日天府副班未绑定双流主班大队。")

        assigned_people = [value for key, value in row.items() if key in POSTS and pd.notna(value)]
        for person in assigned_people:
            prev_days = duty_history[person]
            if prev_days:
                diff = (pd.to_datetime(day) - pd.to_datetime(prev_days[-1])).days
                if diff == 1:
                    issues.append(f"{person} 出现连续值班。")
                elif diff < 3:
                    issues.append(f"{person} 间隔不足3天。")
            duty_history[person].append(day)

        rows.append({"日期": day, "违规提示": "；".join(issues)})

    return pd.DataFrame(rows)


def build_statistics(
    schedule_df: pd.DataFrame,
    problem: dict[str, Any],
    fleet_meta: dict[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """按人员和大队汇总月度与年度统计。"""
    p2dq = problem["person_to_dq"]

    person_counts: dict[str, Counter] = defaultdict(Counter)
    dq_counts: dict[str, Counter] = defaultdict(Counter)

    for _, row in schedule_df.iterrows():
        for post in POSTS:
            if post not in row or pd.isna(row[post]):
                continue
            person = row[post]
            dq = p2dq.get(person, "")
            person_counts[person][post] += 1
            person_counts[person]["总次数"] += 1
            dq_counts[dq][post] += 1
            dq_counts[dq]["总次数"] += 1
            if post in {"双流主班", "天府主班"}:
                dq_counts[dq]["主班次数"] += 1

        fleet_leader = row["机队总负责"]
        if pd.notna(fleet_leader) and fleet_leader:
            person_counts[fleet_leader]["机队总负责"] += 1
            dq_counts[p2dq.get(fleet_leader, "")]["机队总负责"] += 1

    annual_person = problem.get("annual_person_counts", {})
    annual_dq = problem.get("annual_dq_main_counts", {})

    person_rows = []
    for person in sorted(problem["all_people"]):
        counts = person_counts.get(person, Counter())
        person_rows.append(
            {
                "姓名": person,
                "大队": p2dq.get(person, ""),
                **{post: counts.get(post, 0) for post in POSTS},
                "机队总负责": counts.get("机队总负责", 0),
                "本月总次数": counts.get("总次数", 0),
                "年度累计值班次数": annual_person.get(person, 0) + counts.get("总次数", 0),
            }
        )

    dq_rows = []
    for dq in problem["dq_list"]:
        counts = dq_counts.get(dq, Counter())
        dq_rows.append(
            {
                "大队": dq,
                **{post: counts.get(post, 0) for post in POSTS},
                "机队总负责": counts.get("机队总负责", 0),
                "本月总次数": counts.get("总次数", 0),
                "本月主班次数": counts.get("主班次数", 0),
                "年度累计主班次数": annual_dq.get(dq, 0) + counts.get("主班次数", 0),
            }
        )

    return pd.DataFrame(person_rows), pd.DataFrame(dq_rows)


def analyze_rotation(
    schedule_df: pd.DataFrame,
    problem: dict[str, Any],
    solver_meta: dict[str, Any],
) -> dict[str, Any]:
    """汇总主班轮转质量，并生成高层提示信息。"""
    history = problem.get("recent_main_history", [])
    dq_list = problem["dq_list"]

    timeline_rows = []
    full_sequence = list(history) + [
        {
            "date": row["日期"],
            "main_dqs": sorted({row["双流主班大队"], row["天府主班大队"]}),
        }
        for _, row in schedule_df.iterrows()
    ]

    alerts: list[str] = []
    summary_rows = []

    for dq in dq_list:
        presence = [int(dq in item["main_dqs"]) for item in full_sequence]
        current_presence = presence[-len(schedule_df) :]

        longest_absence = 0
        current_absence = 0
        for flag in presence:
            if flag == 0:
                current_absence += 1
                longest_absence = max(longest_absence, current_absence)
            else:
                current_absence = 0

        concentration_peak = 0
        if len(current_presence) >= 5:
            concentration_peak = max(sum(current_presence[idx : idx + 5]) for idx in range(len(current_presence) - 4))
        else:
            concentration_peak = sum(current_presence)

        main_days = sum(current_presence)
        monthly_sl = int((schedule_df["双流主班大队"] == dq).sum())
        monthly_tf = int((schedule_df["天府主班大队"] == dq).sum())
        yearly_total = problem.get("annual_dq_main_counts", {}).get(dq, 0) + main_days

        if longest_absence >= 4:
            alerts.append(f"{dq} 连续缺席主班达到 {longest_absence} 天，需要重点补偿。")
        if concentration_peak >= 4:
            alerts.append(f"{dq} 在5天窗口内出现 {concentration_peak} 次主班，存在集中值班风险。")

        summary_rows.append(
            {
                "大队": dq,
                "双流主班次数": monthly_sl,
                "天府主班次数": monthly_tf,
                "本月主班天数": main_days,
                "年度累计主班次数": yearly_total,
                "最长连续缺席天数": longest_absence,
                "5天窗口峰值": concentration_peak,
            }
        )

        for row_idx, row in schedule_df.iterrows():
            timeline_rows.append({"日期": row["日期"], "大队": dq, "是否主班": current_presence[row_idx]})

    summary_df = pd.DataFrame(summary_rows).sort_values("大队", ignore_index=True)
    balance_gap = int(summary_df["本月主班天数"].max() - summary_df["本月主班天数"].min()) if not summary_df.empty else 0
    if balance_gap >= 3:
        alerts.append(f"本月各大队主班分布差值达到 {balance_gap}，轮转不均衡。")

    score = max(
        0,
        100
        - 12 * sum(item >= 4 for item in summary_df["最长连续缺席天数"])
        - 8 * sum(item >= 4 for item in summary_df["5天窗口峰值"])
        - 5 * balance_gap
        - 3 * int(solver_meta.get("soft_violations", {}).get("person_gap", 0)),
    )

    return {
        "score": score,
        "alerts": alerts,
        "summary_df": summary_df,
        "timeline_df": pd.DataFrame(timeline_rows),
    }


def build_explanations(
    schedule_df: pd.DataFrame,
    problem: dict[str, Any],
    solved: dict[str, Any],
    fleet_meta: dict[str, Any],
) -> pd.DataFrame:
    """为排班表中的每条安排生成可读性较强的解释说明。"""
    p2dq = problem["person_to_dq"]
    annual_dq = problem.get("annual_dq_main_counts", {})
    fixed_lookup = {(item["date"], item["post"]): item["person"] for item in problem.get("fixed_assignments", [])}
    duty_history: dict[str, list[str]] = defaultdict(list)
    dq_main_counter = Counter(annual_dq)

    rows: list[dict[str, str]] = []

    for _, row in schedule_df.sort_values("日期").iterrows():
        day = row["日期"]
        is_special = row["是否周末/节假日"] == "是"

        for post in POSTS:
            if post not in row or pd.isna(row[post]):
                continue

            person = row[post]
            dq = p2dq.get(person, "")
            reasons: list[str] = []

            if (day, post) in fixed_lookup:
                reasons.append("该岗位为人工指定，系统直接锁定。")
            else:
                if post in {"双流主班", "天府主班"}:
                    current_min = min(dq_main_counter.values() or [0])
                    if dq_main_counter[dq] == current_min:
                        reasons.append("所属大队当前主班累计处于较低水平，优先补偿。")
                    reasons.append("该安排未触发连续2天主班硬约束或仅在放松阶段产生最小代价。")
                if duty_history[person]:
                    gap = (pd.to_datetime(day) - pd.to_datetime(duty_history[person][-1])).days
                    reasons.append(f"最近一次值班距今 {gap} 天，满足或接近间隔要求。")
                else:
                    reasons.append("本月此前未值班，有利于人员均衡。")

                if not is_special and post in {"双流主班", "双流副班(空勤)", "天府主班"}:
                    reasons.append("工作日三空勤岗位按不同大队分散安排。")
                if is_special and post in {"双流主班", "双流副班(空勤)", "天府主班"}:
                    reasons.append("周末/节假日三空勤岗位按不同大队分散安排。")
                if not is_special and post == "双流副班(地勤)":
                    reasons.append("该岗位按规则绑定天府主班所属大队。")
                if is_special and post == "双流副班(地勤)":
                    reasons.append("该岗位按周末/节假日规则绑定天府主班所属大队。")
                if is_special and post == "天府副班":
                    reasons.append("该岗位按周末/节假日规则绑定双流主班所属大队。")

            rows.append(
                {
                    "日期": day,
                    "岗位": post,
                    "人员": person,
                    "解释": f"{day} {post} 选择 {person}，因为：" + " ".join(f"- {reason}" for reason in reasons),
                }
            )
            duty_history[person].append(day)

        fleet_leader = row["机队总负责"]
        if fleet_leader:
            rows.append(
                {
                    "日期": day,
                    "岗位": "机队总负责",
                    "人员": fleet_leader,
                    "解释": fleet_meta["leader_reasons"].get(day, ""),
                }
            )

        dq_main_counter[row["双流主班大队"]] += 1
        dq_main_counter[row["天府主班大队"]] += 1

    return pd.DataFrame(rows)


def export_schedule_workbook(
    schedule_df: pd.DataFrame,
    person_stats_df: pd.DataFrame,
    dq_stats_df: pd.DataFrame,
    rotation_df: pd.DataFrame,
    explanations_df: pd.DataFrame,
) -> bytes:
    """将排班结果导出为带格式的 Excel 工作簿。"""
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        schedule_df.to_excel(writer, sheet_name="排班表", index=False)
        person_stats_df.to_excel(writer, sheet_name="人员统计", index=False)
        dq_stats_df.to_excel(writer, sheet_name="大队统计", index=False)
        rotation_df.to_excel(writer, sheet_name="轮转分析", index=False)
        explanations_df.to_excel(writer, sheet_name="解释说明", index=False)

    buffer.seek(0)
    workbook = load_workbook(buffer)
    header_fill = PatternFill("solid", fgColor="1F2937")
    header_font = Font(color="FFFFFF", bold=True)

    # 为所有工作表统一应用表头样式，并做基础列宽调整。
    for sheet in workbook.worksheets:
        for cell in sheet[1]:
            cell.fill = header_fill
            cell.font = header_font

        for column in sheet.columns:
            max_len = max(len(str(cell.value or "")) for cell in column)
            sheet.column_dimensions[column[0].column_letter].width = min(max(max_len + 2, 10), 36)

    schedule_sheet = workbook["排班表"]
    header_map = {cell.value: cell.column for cell in schedule_sheet[1]}
    # 在主排班表中高亮岗位列，便于快速查看。
    for role, color in ROLE_COLORS.items():
        column_idx = header_map.get(role)
        if not column_idx:
            continue
        fill = PatternFill("solid", fgColor=color)
        for row in range(2, schedule_sheet.max_row + 1):
            schedule_sheet.cell(row=row, column=column_idx).fill = fill

    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output.getvalue()
