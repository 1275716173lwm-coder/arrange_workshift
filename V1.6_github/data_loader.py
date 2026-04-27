from __future__ import annotations

"""读取过往排班数据"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from io import BytesIO
from typing import Any

import chinese_calendar as cc
import pandas as pd


POSTS = [
    "双流主班",
    "双流副班(空勤)",
    "双流副班(地勤)",
    "天府主班",
    "天府副班",
]

AIR_POSTS = {"双流主班", "双流副班(空勤)", "天府主班"}
GROUND_POSTS = {"双流副班(地勤)", "天府副班"}
MAIN_POSTS = {"双流主班", "天府主班"}


@dataclass
class PersonRecord:
    """读取人员信息并处理"""
    name: str
    dq: str
    category: str
    is_brigade_leader: bool = False
    can_be_fleet_leader: bool = False
    source: str = ""
    allowed_posts: set[str] = field(default_factory=set)


def normalize_name(value: Any) -> str | None:
    """姓名标准化"""
    if pd.isna(value):
        return None
    text = str(value).strip().replace("，", ",").replace("、", ",")
    if not text or text.lower() == "nan":
        return None
    return text


def split_names(value: Any) -> list[str]:
    """读取逗号分隔的人名"""
    text = normalize_name(value)
    if not text:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def month_dates(year: int, month: int) -> list[date]:
    """加载日历"""
    start = date(year, month, 1)
    end = date(year + (month == 12), 1 if month == 12 else month + 1, 1)
    current = start
    dates: list[date] = []
    while current < end:
        dates.append(current)
        current += timedelta(days=1)
    return dates


def date_to_str(value: date | datetime | pd.Timestamp | str) -> str:
    if isinstance(value, str):
        return str(pd.to_datetime(value).date())
    if isinstance(value, pd.Timestamp):
        return str(value.date())
    if isinstance(value, datetime):
        return str(value.date())
    return str(value)


def detect_special_dates(dates: list[date]) -> set[str]:
    """标记周末节假日。"""
    return {str(day) for day in dates if not cc.is_workday(day)}


def build_calendar_frame(year: int, month: int) -> pd.DataFrame:
    """生成可视化日历"""
    rows = []
    for day in month_dates(year, month):
        rows.append(
            {
                "日期": str(day),
                "星期": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][day.weekday()],
                "是否周末/节假日": not cc.is_workday(day),
            }
        )
    return pd.DataFrame(rows)


def _register_person(
    registry: dict[str, PersonRecord],
    *,
    name: str | None,
    dq: str,
    category: str,
    is_brigade_leader: bool = False,
    can_be_fleet_leader: bool = False,
    source: str = "",
) -> None:
    """将人员写入注册表"""
    if not name:
        return

    role_allowed_posts = set(AIR_POSTS if category == "air" else GROUND_POSTS)

    existing = registry.get(name)
    if existing:
        if existing.category != category:
            existing.category = "air" if "air" in {existing.category, category} else category
            existing.allowed_posts = set(AIR_POSTS if existing.category == "air" else GROUND_POSTS)
        else:
            existing.allowed_posts.update(role_allowed_posts)
        existing.is_brigade_leader = existing.is_brigade_leader or is_brigade_leader
        existing.can_be_fleet_leader = existing.can_be_fleet_leader or can_be_fleet_leader
        if not existing.dq:
            existing.dq = dq
        return

    registry[name] = PersonRecord(
        name=name,
        dq=dq,
        category=category,
        is_brigade_leader=is_brigade_leader,
        can_be_fleet_leader=can_be_fleet_leader,
        source=source,
        allowed_posts=role_allowed_posts,
    )


def load_people_excel(file: str | BytesIO | Any) -> dict[str, Any]:
    """加载人员数据，得出排班资格"""
    df_dadui = pd.read_excel(file, sheet_name="dadui")
    df_zhongdui = pd.read_excel(file, sheet_name="zhongdui")

    registry: dict[str, PersonRecord] = {}
    leaders_by_dq: dict[str, list[str]] = {}

    for _, row in df_dadui.iterrows():
        dq = normalize_name(row.get("大队"))
        if not dq:
            continue

        brigade_leaders = []

        for leader_name in split_names(row.get("大队长")):
            brigade_leaders.append(leader_name)
            _register_person(
                registry,
                name=leader_name,
                dq=dq,
                category="air",
                is_brigade_leader=True,
                can_be_fleet_leader=True,
                source="dadui",
            )

        for leader_name in split_names(row.get("副大队长_飞行")):
            brigade_leaders.append(leader_name)
            _register_person(
                registry,
                name=leader_name,
                dq=dq,
                category="air",
                is_brigade_leader=True,
                can_be_fleet_leader=True,
                source="dadui",
            )

        for leader_name in split_names(row.get("副大队长_地勤")):
            _register_person(
                registry,
                name=leader_name,
                dq=dq,
                category="ground",
                is_brigade_leader=True,
                can_be_fleet_leader=False,
                source="dadui",
            )

        for member_name in split_names(row.get("党总支书记")):
            _register_person(
                registry,
                name=member_name,
                dq=dq,
                category="ground",
                is_brigade_leader=False,
                can_be_fleet_leader=False,
                source="dadui",
            )

        leaders_by_dq[dq] = sorted(set(brigade_leaders))

    for _, row in df_zhongdui.iterrows():
        dq = normalize_name(row.get("大队"))
        if not dq:
            continue

        for member_name in split_names(row.get("中队长")):
            _register_person(registry, name=member_name, dq=dq, category="air", source="zhongdui")
        for member_name in split_names(row.get("副中队长")):
            _register_person(registry, name=member_name, dq=dq, category="air", source="zhongdui")
        for member_name in split_names(row.get("书记")):
            _register_person(registry, name=member_name, dq=dq, category="ground", source="zhongdui")

    people_df = pd.DataFrame(
        [
            {
                "姓名": item.name,
                "大队": item.dq,
                "类别": "空勤" if item.category == "air" else "地勤",
                "是否大队领导": item.is_brigade_leader,
                "可担任机队总负责": item.can_be_fleet_leader,
                "可排岗位": "、".join(sorted(item.allowed_posts)),
            }
            for item in registry.values()
        ]
    ).sort_values(["大队", "类别", "姓名"], ignore_index=True)

    person_to_dq = {item.name: item.dq for item in registry.values()}
    person_allowed_posts = {item.name: set(item.allowed_posts) for item in registry.values()}
    auto_air = sorted(item.name for item in registry.values() if item.category == "air" and not item.is_brigade_leader)
    auto_ground = sorted(item.name for item in registry.values() if item.category == "ground" and not item.is_brigade_leader)
    auto_people = sorted(set(auto_air + auto_ground))
    all_people = sorted(registry.keys())
    dq_list = sorted({item.dq for item in registry.values() if item.dq})

    return {
        "records": registry,
        "people_df": people_df,
        "all_people": all_people,
        "auto_people": auto_people,
        "auto_air": auto_air,
        "auto_ground": auto_ground,
        "person_to_dq": person_to_dq,
        "person_allowed_posts": person_allowed_posts,
        "leaders_by_dq": leaders_by_dq,
        "leader_pool": sorted({name for names in leaders_by_dq.values() for name in names}),
        "dq_list": dq_list,
    }


def load_leave_excel(file: str | BytesIO | Any) -> dict[str, set[str]]:
    """加载请假数据"""
    df = pd.read_excel(file)
    df.columns = [str(col).strip() for col in df.columns]

    leave_map: dict[str, set[str]] = {}
    column_set = set(df.columns)

    if {"姓名", "日期"} <= column_set:
        rows = df[["姓名", "日期"]].dropna()
        for _, row in rows.iterrows():
            name = normalize_name(row["姓名"])
            if not name:
                continue
            leave_map.setdefault(date_to_str(row["日期"]), set()).add(name)
        return leave_map

    for _, row in df.iterrows():
        name = normalize_name(row.iloc[0])
        if not name:
            continue
        for value in row.iloc[1:]:
            if pd.isna(value):
                continue
            leave_map.setdefault(date_to_str(value), set()).add(name)

    return leave_map


def _read_optional_sheet(xls: pd.ExcelFile, names: list[str]) -> pd.DataFrame | None:
    """返回第一个匹配到的可选工作表。"""
    for name in names:
        if name in xls.sheet_names:
            return pd.read_excel(xls, sheet_name=name)
    return None


def _pick_first_column(columns: list[str], candidates: list[str]) -> str | None:
    """从候选别名中找到第一个可用列名。"""
    for candidate in candidates:
        if candidate in columns:
            return candidate
    return None


def _safe_int(value: Any) -> int:
    """尽量稳妥地将导入的历史统计值解析为整数。"""
    if pd.isna(value):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(str(value).strip()))
        except (TypeError, ValueError):
            return 0


def load_history_excel(file: str | BytesIO | Any) -> dict[str, Any]:
    """从 Excel 中加载最近轮转历史和年度汇总统计。"""
    xls = pd.ExcelFile(file)

    recent_df = _read_optional_sheet(xls, ["recent_main", "最近主班", "主班历史"])
    schedule_df = _read_optional_sheet(xls, ["排班表", "schedule", "schedule_result"])
    person_df = _read_optional_sheet(xls, ["person_yearly", "人员年度", "人员统计"])
    dq_df = _read_optional_sheet(xls, ["dq_yearly", "大队年度", "大队统计"])
    leader_df = _read_optional_sheet(xls, ["leader_yearly", "机队总负责年度", "领导统计"])

    recent_main_history: list[dict[str, Any]] = []
    if recent_df is not None and not recent_df.empty:
        recent_df.columns = [str(col).strip() for col in recent_df.columns]
        for _, row in recent_df.iterrows():
            day = row.get("日期")
            if pd.isna(day):
                continue
            main_dqs = []
            for col in ("双流主班大队", "天府主班大队"):
                dq = normalize_name(row.get(col))
                if dq:
                    main_dqs.append(dq)
            recent_main_history.append({"date": date_to_str(day), "main_dqs": sorted(set(main_dqs))})
        recent_main_history.sort(key=lambda item: item["date"])
    elif schedule_df is not None and not schedule_df.empty:
        schedule_df.columns = [str(col).strip() for col in schedule_df.columns]
        if {"日期", "双流主班大队", "天府主班大队"} <= set(schedule_df.columns):
            timeline_df = schedule_df.sort_values("日期").tail(3)
            for _, row in timeline_df.iterrows():
                recent_main_history.append(
                    {
                        "date": date_to_str(row["日期"]),
                        "main_dqs": sorted(
                            {
                                dq
                                for dq in (
                                    normalize_name(row.get("双流主班大队")),
                                    normalize_name(row.get("天府主班大队")),
                                )
                                if dq
                            }
                        ),
                    }
                )

    annual_person_counts: dict[str, int] = {}
    if person_df is not None and not person_df.empty:
        person_df.columns = [str(col).strip() for col in person_df.columns]
        name_col = _pick_first_column(list(person_df.columns), ["姓名", "人员"])
        count_col = _pick_first_column(
            list(person_df.columns),
            ["年度累计值班次数", "年度值班次数", "年度总次数", "次数"],
        )
        if name_col is None or count_col is None:
            person_df = None
    if person_df is not None and not person_df.empty:
        for _, row in person_df.iterrows():
            name = normalize_name(row.get(name_col))
            if name:
                annual_person_counts[name] = _safe_int(row.get(count_col, 0))

    annual_dq_main_counts: dict[str, int] = {}
    if dq_df is not None and not dq_df.empty:
        dq_df.columns = [str(col).strip() for col in dq_df.columns]
        dq_col = _pick_first_column(list(dq_df.columns), ["大队"])
        count_col = _pick_first_column(
            list(dq_df.columns),
            ["年度累计主班次数", "年度主班次数", "年度主班天数", "次数"],
        )
        if dq_col is None or count_col is None:
            dq_df = None
    if dq_df is not None and not dq_df.empty:
        for _, row in dq_df.iterrows():
            dq = normalize_name(row.get(dq_col))
            if dq:
                annual_dq_main_counts[dq] = _safe_int(row.get(count_col, 0))

    annual_leader_counts: dict[str, int] = {}
    if leader_df is not None and not leader_df.empty:
        leader_df.columns = [str(col).strip() for col in leader_df.columns]
        leader_col = _pick_first_column(list(leader_df.columns), ["姓名", "领导"])
        count_col = _pick_first_column(
            list(leader_df.columns),
            ["年度机队总负责次数", "年度累计机队总负责次数", "次数"],
        )
        if leader_col is None or count_col is None:
            leader_df = None
    if leader_df is not None and not leader_df.empty:
        for _, row in leader_df.iterrows():
            leader = normalize_name(row.get(leader_col))
            if leader:
                annual_leader_counts[leader] = _safe_int(row.get(count_col, 0))

    return {
        "recent_main_history": recent_main_history[-3:],
        "annual_person_counts": annual_person_counts,
        "annual_dq_main_counts": annual_dq_main_counts,
        "annual_leader_counts": annual_leader_counts,
        "history_summary": {
            "source_file": getattr(file, "name", ""),
            "sheet_names": list(xls.sheet_names),
            "person_count_rows": len(annual_person_counts),
            "dq_count_rows": len(annual_dq_main_counts),
            "leader_count_rows": len(annual_leader_counts),
            "recent_main_rows": len(recent_main_history[-3:]),
        },
    }


def build_people_template() -> dict[str, pd.DataFrame]:
    """构造供用户填写的人员示例模板。"""
    dadui = pd.DataFrame(
        [
            {
                "大队": "二大队",
                "大队长": "张队长",
                "副大队长_飞行": "李飞行,王飞行",
                "副大队长_地勤": "赵地勤",
                "党总支书记": "周书记",
            }
        ]
    )
    zhongdui = pd.DataFrame(
        [
            {"大队": "二大队", "中队": 1, "中队长": "张三", "副中队长": "李四,王五", "书记": "赵六"},
            {"大队": "三大队", "中队": 1, "中队长": "钱七", "副中队长": "孙八", "书记": "周九"},
        ]
    )
    return {"dadui": dadui, "zhongdui": zhongdui}


def build_history_template() -> dict[str, pd.DataFrame]:
    """构造用于录入历史排班统计的示例模板。"""
    recent_main = pd.DataFrame(
        [
            {"日期": "2026-04-28", "双流主班大队": "二大队", "天府主班大队": "三大队"},
            {"日期": "2026-04-29", "双流主班大队": "四大队", "天府主班大队": "二大队"},
            {"日期": "2026-04-30", "双流主班大队": "三大队", "天府主班大队": "四大队"},
        ]
    )
    person_yearly = pd.DataFrame(
        [
            {"姓名": "张三", "年度值班次数": 5},
            {"姓名": "李四", "年度值班次数": 4},
        ]
    )
    dq_yearly = pd.DataFrame(
        [
            {"大队": "二大队", "年度主班次数": 10},
            {"大队": "三大队", "年度主班次数": 8},
        ]
    )
    leader_yearly = pd.DataFrame(
        [
            {"姓名": "张队长", "年度机队总负责次数": 6},
            {"姓名": "李飞行", "年度机队总负责次数": 4},
        ]
    )
    return {
        "recent_main": recent_main,
        "person_yearly": person_yearly,
        "dq_yearly": dq_yearly,
        "leader_yearly": leader_yearly,
    }


def build_leave_template() -> pd.DataFrame:
    """构造请假表示例模板。"""
    return pd.DataFrame(
        [
            {"姓名": "张三", "日期": "2026-05-03"},
            {"姓名": "李四", "日期": "2026-05-04"},
        ]
    )


def workbook_bytes(sheets: dict[str, pd.DataFrame]) -> bytes:
    """将一个或多个数据表序列化为内存中的 Excel 文件。"""
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for sheet_name, df in sheets.items():
            df.to_excel(writer, sheet_name=sheet_name, index=False)
    buffer.seek(0)
    return buffer.getvalue()
