from __future__ import annotations

"""用于月度排班问题的约束规划求解器。"""

from dataclasses import dataclass
from typing import Any

from ortools.sat.python import cp_model

from data_loader import AIR_POSTS, GROUND_POSTS, MAIN_POSTS, POSTS


@dataclass(frozen=True)
class RelaxationProfile:
    """当严格求解失败时使用的一组具名放宽规则。"""
    name: str
    soften_four_day_window: bool = False
    soften_consecutive_main: bool = False


def _bool_and(model: cp_model.CpModel, left: Any, right: Any, name: str) -> cp_model.IntVar:
    """创建一个表示两个布尔表达式逻辑与结果的 BoolVar。"""
    both = model.NewBoolVar(name)
    model.Add(both <= left)
    model.Add(both <= right)
    model.Add(both >= left + right - 1)
    return both


def _value_for_timeline(
    history_map: dict[str, dict[str, int]],
    current_vars: dict[tuple[str, str], cp_model.IntVar],
    day: str,
    dq: str,
) -> Any:
    """从历史记录或当前模型时间线上读取某大队的主班标记。"""
    if day in history_map:
        return history_map[day].get(dq, 0)
    return current_vars[(day, dq)]


def _create_profiles(strict_mode: bool) -> list[RelaxationProfile]:
    """根据当前模式决定本次尝试的求解配置序列。"""
    if strict_mode:
        return [RelaxationProfile(name="严格模式")]
    return [
        RelaxationProfile(name="标准求解"),
        RelaxationProfile(name="放松4天轮转窗口", soften_four_day_window=True),
        RelaxationProfile(
            name="放松4天窗口和连续主班",
            soften_four_day_window=True,
            soften_consecutive_main=True,
        ),
    ]


def solve_schedule(problem: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    """依次尝试一个或多个配置，并返回首个可行排班结果。"""
    profiles = _create_profiles(bool(config.get("strict_mode")))
    failures: list[str] = []

    for profile in profiles:
        result = _solve_once(problem, config, profile)
        if result["status"] == "ok":
            result["attempt_failures"] = failures
            return result
        failures.append(f"{profile.name}: {result.get('reason', '无可行解')}")

    return {
        "status": "fail",
        "reason": "所有求解阶段都未找到可行解，请检查固定排班、请假与人员资格是否冲突。",
        "attempt_failures": failures,
    }


def _solve_once(problem: dict[str, Any], config: dict[str, Any], profile: RelaxationProfile) -> dict[str, Any]:
    """为单个放宽配置构建并求解一个 CP-SAT 模型。"""
    model = cp_model.CpModel()

    dates: list[str] = list(problem["dates"])
    special_dates = set(problem["special_dates"])
    all_people: list[str] = list(problem["all_people"])
    auto_people = set(problem["auto_people"])
    auto_air = set(problem["auto_air"])
    auto_ground = set(problem["auto_ground"])
    dq_list: list[str] = list(problem["dq_list"])
    person_to_dq: dict[str, str] = dict(problem["person_to_dq"])
    person_allowed_posts: dict[str, set[str]] = {
        name: set(posts) for name, posts in problem.get("person_allowed_posts", {}).items()
    }
    leave_map: dict[str, set[str]] = {k: set(v) for k, v in problem.get("leave_map", {}).items()}
    fixed_map = {(item["date"], item["post"]): item["person"] for item in problem.get("fixed_assignments", [])}
    annual_person_counts: dict[str, int] = dict(problem.get("annual_person_counts", {}))
    annual_dq_main_counts: dict[str, int] = dict(problem.get("annual_dq_main_counts", {}))
    history = list(problem.get("recent_main_history", []))

    weights = {
        "rotation": int(config["weights"].get("rotation", 1200)),
        "dq_balance": int(config["weights"].get("dq_balance", 180)),
        "annual_fairness": int(config["weights"].get("annual_fairness", 140)),
        "person_balance": int(config["weights"].get("person_balance", 120)),
        "person_gap": int(config["weights"].get("person_gap", 160)),
        "correction": int(config["weights"].get("correction", 100)),
    }

    # 工作日和特殊日期对应的必排岗位集合不同。
    active_posts = {
        day: POSTS if day in special_dates else [post for post in POSTS if post != "天府副班"]
        for day in dates
    }

    # 决策变量：某人在某天是否被安排到某岗位。
    x: dict[tuple[str, str, str], cp_model.IntVar] = {}
    for day in dates:
        for post in active_posts[day]:
            for person in all_people:
                x[(day, post, person)] = model.NewBoolVar(f"x_{day}_{post}_{person}")

    for day in dates:
        for post in active_posts[day]:
            model.Add(sum(x[(day, post, person)] for person in all_people) == 1)

    for day in dates:
        for person in all_people:
            person_vars = [x[(day, post, person)] for post in active_posts[day]]
            model.Add(sum(person_vars) <= 1)

    for (day, post), fixed_person in fixed_map.items():
        if day not in active_posts or post not in active_posts[day]:
            continue
        for person in all_people:
            model.Add(x[(day, post, person)] == int(person == fixed_person))

    for day in dates:
        for post in active_posts[day]:
            for person in all_people:
                if (day, post) in fixed_map:
                    continue

                allowed = person in auto_people
                if person_allowed_posts:
                    allowed = allowed and post in person_allowed_posts.get(person, set())
                if post in AIR_POSTS:
                    allowed = allowed and person in auto_air
                if post in GROUND_POSTS:
                    allowed = allowed and person in auto_ground
                if person in leave_map.get(day, set()):
                    allowed = False

                if not allowed:
                    model.Add(x[(day, post, person)] == 0)

    # 派生出的日值班标记，可简化间隔和工作量约束的表达。
    duty_by_person_day: dict[tuple[str, str], cp_model.IntVar] = {}
    for day in dates:
        for person in all_people:
            duty = model.NewBoolVar(f"duty_{day}_{person}")
            model.Add(duty == sum(x[(day, post, person)] for post in active_posts[day]))
            duty_by_person_day[(day, person)] = duty

    for day in dates:
        if day in special_dates:
            special_air_posts = ["双流主班", "双流副班(空勤)", "天府主班"]
            for dq in dq_list:
                for idx, post_left in enumerate(special_air_posts):
                    for post_right in special_air_posts[idx + 1 :]:
                        left_count = sum(
                            x[(day, post_left, person)]
                            for person in all_people
                            if person_to_dq.get(person) == dq
                        )
                        right_count = sum(
                            x[(day, post_right, person)]
                            for person in all_people
                            if person_to_dq.get(person) == dq
                        )
                        model.Add(left_count + right_count <= 1)

            for dq in dq_list:
                ground_count = sum(
                    x[(day, "双流副班(地勤)", person)]
                    for person in all_people
                    if person_to_dq.get(person) == dq
                )
                tf_main_count = sum(
                    x[(day, "天府主班", person)]
                    for person in all_people
                    if person_to_dq.get(person) == dq
                )
                model.Add(ground_count == tf_main_count)

            if "天府副班" in active_posts[day]:
                for dq in dq_list:
                    sl_main = sum(
                        x[(day, "双流主班", person)]
                        for person in all_people
                        if person_to_dq.get(person) == dq
                    )
                    tf_deputy = sum(
                        x[(day, "天府副班", person)]
                        for person in all_people
                        if person_to_dq.get(person) == dq
                    )
                    model.Add(sl_main == tf_deputy)
            continue

        workday_air_posts = ["双流主班", "双流副班(空勤)", "天府主班"]
        for dq in dq_list:
            for idx, post_left in enumerate(workday_air_posts):
                for post_right in workday_air_posts[idx + 1 :]:
                    left_count = sum(
                        x[(day, post_left, person)]
                        for person in all_people
                        if person_to_dq.get(person) == dq
                    )
                    right_count = sum(
                        x[(day, post_right, person)]
                        for person in all_people
                        if person_to_dq.get(person) == dq
                    )
                    model.Add(left_count + right_count <= 1)

        for dq in dq_list:
            ground_count = sum(
                x[(day, "双流副班(地勤)", person)]
                for person in all_people
                if person_to_dq.get(person) == dq
            )
            tf_main_count = sum(
                x[(day, "天府主班", person)]
                for person in all_people
                if person_to_dq.get(person) == dq
            )
            model.Add(ground_count == tf_main_count)

    # 跟踪每个大队在某天是否出现在任一主班岗位上。
    main_presence: dict[tuple[str, str], cp_model.IntVar] = {}
    current_main_total: dict[str, cp_model.IntVar] = {}
    for dq in dq_list:
        current_day_flags = []
        for day in dates:
            flag = model.NewBoolVar(f"main_presence_{day}_{dq}")
            assign_count = sum(
                x[(day, post, person)]
                for post in ("双流主班", "天府主班")
                for person in all_people
                if person_to_dq.get(person) == dq
            )
            model.Add(assign_count >= 1).OnlyEnforceIf(flag)
            model.Add(assign_count == 0).OnlyEnforceIf(flag.Not())
            main_presence[(day, dq)] = flag
            current_day_flags.append(flag)

        total = model.NewIntVar(0, len(dates), f"main_total_{dq}")
        model.Add(total == sum(current_day_flags))
        current_main_total[dq] = total

    history_days = [item["date"] for item in history]
    history_map = {item["date"]: {dq: int(dq in item.get("main_dqs", [])) for dq in dq_list} for item in history}
    full_timeline = history_days + dates

    # 软约束通过带权惩罚项进入目标函数。
    penalties: list[Any] = []
    relaxed_rules: list[str] = []
    violation_trackers = {"four_day_window": [], "consecutive_main": [], "person_gap": [], "dq_concentration": []}

    if profile.soften_four_day_window:
        relaxed_rules.append("任意连续4天至少1次主班")
    if profile.soften_consecutive_main:
        relaxed_rules.append("同一大队不可连续2天主班")

    for dq in dq_list:
        for idx in range(len(full_timeline) - 1):
            left_day = full_timeline[idx]
            right_day = full_timeline[idx + 1]
            left = _value_for_timeline(history_map, main_presence, left_day, dq)
            right = _value_for_timeline(history_map, main_presence, right_day, dq)
            if profile.soften_consecutive_main:
                repeated = model.NewBoolVar(f"repeat_{dq}_{idx}")
                if isinstance(left, int) and isinstance(right, int):
                    model.Add(repeated == int(left + right >= 2))
                elif isinstance(left, int):
                    if left == 0:
                        model.Add(repeated == 0)
                    else:
                        model.Add(repeated == right)
                elif isinstance(right, int):
                    if right == 0:
                        model.Add(repeated == 0)
                    else:
                        model.Add(repeated == left)
                else:
                    model.Add(repeated >= left + right - 1)
                    model.Add(repeated <= left)
                    model.Add(repeated <= right)
                penalties.append(repeated * weights["rotation"] * 8)
                violation_trackers["consecutive_main"].append(repeated)
            else:
                model.Add(left + right <= 1)

        for idx in range(len(full_timeline) - 3):
            window_days = full_timeline[idx : idx + 4]
            expr = sum(_value_for_timeline(history_map, main_presence, day, dq) for day in window_days)
            if profile.soften_four_day_window:
                missing = model.NewBoolVar(f"missing_{dq}_{idx}")
                model.Add(expr + missing >= 1)
                penalties.append(missing * weights["rotation"] * 10)
                violation_trackers["four_day_window"].append(missing)
            else:
                model.Add(expr >= 1)

        for idx in range(max(0, len(dates) - 4)):
            days_window = dates[idx : idx + 5]
            overflow = model.NewIntVar(0, 5, f"dq_overflow_{dq}_{idx}")
            model.Add(overflow >= sum(main_presence[(day, dq)] for day in days_window) - 3)
            penalties.append(overflow * weights["rotation"] * 2)
            violation_trackers["dq_concentration"].append(overflow)

    # 在可排班人员之间平衡月度和年度工作量。
    person_load: dict[str, cp_model.IntVar] = {}
    total_slots = sum(len(active_posts[day]) for day in dates)
    avg_month_load = max(1, total_slots // max(1, len(problem["auto_people"])))
    max_annual_person = max(annual_person_counts.values(), default=0)

    for person in all_people:
        monthly = model.NewIntVar(0, len(dates), f"month_load_{person}")
        model.Add(monthly == sum(duty_by_person_day[(day, person)] for day in dates))
        person_load[person] = monthly

        if person not in auto_people:
            continue

        annual_total = model.NewIntVar(0, max_annual_person + len(dates) + 5, f"annual_load_{person}")
        model.Add(annual_total == monthly + annual_person_counts.get(person, 0))

        month_diff = model.NewIntVar(0, len(dates) + 5, f"month_diff_{person}")
        model.AddAbsEquality(month_diff, monthly - avg_month_load)
        penalties.append(month_diff * weights["person_balance"])

        annual_diff = model.NewIntVar(0, max_annual_person + len(dates) + 5, f"annual_diff_{person}")
        model.AddAbsEquality(annual_diff, annual_total - avg_month_load - annual_person_counts.get(person, 0))
        penalties.append(annual_diff * weights["annual_fairness"])

    auto_person_loads = [person_load[person] for person in problem["auto_people"]]
    if auto_person_loads:
        max_month_person = model.NewIntVar(0, len(dates), "max_month_person")
        min_month_person = model.NewIntVar(0, len(dates), "min_month_person")
        model.AddMaxEquality(max_month_person, auto_person_loads)
        model.AddMinEquality(min_month_person, auto_person_loads)
        penalties.append((max_month_person - min_month_person) * weights["person_balance"] * 4)

    for person in problem["auto_people"]:
        for idx, day in enumerate(dates[:-1]):
            next_day = dates[idx + 1]
            both = _bool_and(model, duty_by_person_day[(day, person)], duty_by_person_day[(next_day, person)], f"gap1_{day}_{person}")
            penalties.append(both * weights["person_gap"] * 5)
            violation_trackers["person_gap"].append(both)

        for idx, day in enumerate(dates[:-2]):
            third_day = dates[idx + 2]
            both = _bool_and(model, duty_by_person_day[(day, person)], duty_by_person_day[(third_day, person)], f"gap2_{day}_{person}")
            penalties.append(both * weights["person_gap"] * 2)
            violation_trackers["person_gap"].append(both)

    # 在大队之间平衡主班机会，并对历史偏差进行修正。
    dq_annual_totals: dict[str, cp_model.IntVar] = {}
    dq_upper_bound = max(annual_dq_main_counts.values(), default=0) + len(dates) + 5
    for dq in dq_list:
        annual_total = model.NewIntVar(0, dq_upper_bound, f"dq_annual_total_{dq}")
        model.Add(annual_total == current_main_total[dq] + annual_dq_main_counts.get(dq, 0))
        dq_annual_totals[dq] = annual_total

        annual_diff = model.NewIntVar(0, dq_upper_bound, f"dq_diff_{dq}")
        target = max(1, (sum(annual_dq_main_counts.values()) + len(dates) * 2) // max(1, len(dq_list)))
        model.AddAbsEquality(annual_diff, annual_total - target)
        penalties.append(annual_diff * weights["dq_balance"])

    dq_total_vars = list(dq_annual_totals.values())
    if dq_total_vars:
        dq_max = model.NewIntVar(0, dq_upper_bound, "dq_max")
        dq_min = model.NewIntVar(0, dq_upper_bound, "dq_min")
        model.AddMaxEquality(dq_max, dq_total_vars)
        model.AddMinEquality(dq_min, dq_total_vars)
        penalties.append((dq_max - dq_min) * weights["dq_balance"] * 6)

    hist_max = max(annual_dq_main_counts.values(), default=0)
    for dq in dq_list:
        weakness = hist_max - annual_dq_main_counts.get(dq, 0)
        if weakness > 0:
            penalties.append(-current_main_total[dq] * weakness * weights["correction"])

    model.Minimize(sum(penalties))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(config.get("max_time_seconds", 40))
    solver.parameters.num_search_workers = int(config.get("num_workers", 8))
    solver.parameters.relative_gap_limit = float(config.get("relative_gap_limit", 0.01))

    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return {"status": "fail", "reason": f"{profile.name}下未找到可行解"}

    # 将求解后的二元变量还原为按天、按岗位的排班表。
    schedule: dict[str, dict[str, str]] = {}
    for day in dates:
        schedule[day] = {}
        for post in active_posts[day]:
            for person in all_people:
                if solver.Value(x[(day, post, person)]) == 1:
                    schedule[day][post] = person
                    break

    return {
        "status": "ok",
        "schedule": schedule,
        "solver_status": "OPTIMAL" if status == cp_model.OPTIMAL else "FEASIBLE",
        "objective_value": solver.ObjectiveValue(),
        "relaxed_rules": relaxed_rules,
        "profile": profile.name,
        "meta": {
            "main_counts": {dq: solver.Value(current_main_total[dq]) for dq in dq_list},
            "person_loads": {person: solver.Value(person_load[person]) for person in problem["auto_people"]},
            "soft_violations": {
                key: int(sum(solver.Value(var) for var in values)) if values else 0
                for key, values in violation_trackers.items()
            },
        },
    }
