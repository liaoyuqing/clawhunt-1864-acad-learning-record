"""S2-CRM 接口桩（mock）。

本单只依赖 CRM 的一个能力：判断联系人是否为会员。真实对接时把
CrmClient 的实现替换为对 S2-CRM 的 HTTP 调用即可，业务代码无需改动。
对接点见 README「S2-CRM 对接点」。
"""
from __future__ import annotations

from typing import Protocol
from uuid import UUID


class CrmClient(Protocol):
    """S2-CRM 客户端契约（只声明本单需要的最小能力）。"""

    def is_member(self, contact_id: UUID) -> bool:
        """返回该联系人在 CRM 中是否为会员。"""
        ...


class InMemoryCrmClient:
    """本地内存实现，供测试与本地联调使用。数据全部为虚构 UUID。"""

    def __init__(self, member_contact_ids: set[UUID] | None = None) -> None:
        self._members: set[UUID] = set(member_contact_ids or set())

    def add_member(self, contact_id: UUID) -> None:
        self._members.add(contact_id)

    def remove_member(self, contact_id: UUID) -> None:
        self._members.discard(contact_id)

    def is_member(self, contact_id: UUID) -> bool:
        return contact_id in self._members
