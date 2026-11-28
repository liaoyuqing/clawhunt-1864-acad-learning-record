"""报名与课期的内存数据结构（虚构数据，仅用于服务层与测试）。"""
from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class CourseSession:
    """课期：一次开营的课程，包含课期时长（分钟）。"""

    id: UUID
    course_id: UUID
    duration_min: int


@dataclass(frozen=True)
class Enrollment:
    """一条会员/非会员报名。"""

    id: UUID
    contact_id: UUID
    company_id: UUID
    course_id: UUID
    session_id: UUID
