"""JsonStore 业务方法：工作包 + 库存预警持久化。"""

import uuid

from .card_store import CardStore


class WorkPackageLimitError(ValueError):
    """工作包数量已达上限且本次保存的包会被淘汰：拒绝而非静默丢数据。"""


class WorkPackageReplaceConfirmationRequired(ValueError):
    """同机号同描述工作包已存在，导入覆盖前需要用户显式确认。"""

    def __init__(self, reg: str, description: str, matches: list[dict], incoming: dict | None = None):
        super().__init__("发现同机号同描述的已有工作包，需确认后覆盖")
        self.reg = reg
        self.description = description
        self.matches = matches
        self.incoming = incoming or {}


MAX_WORK_PACKAGES = 20


class WorkPackageStore(CardStore):
    # ---------- 工作包数据库 ----------

    @staticmethod
    def _work_package_date_rank(wp: dict, index: int = 0):
        raw_date = str(
            wp.get("date") or (wp.get("aircraft_info") or {}).get("date") or ""
        ).strip().replace(".", "-")[:10]
        date_key = raw_date if len(raw_date) == 10 and raw_date[4] == "-" else "0000-00-00"
        return date_key, str(wp.get("generated_at") or ""), index

    @classmethod
    def _prune_work_packages(cls, wps: list[dict], keep_id: str | None,
                             limit: int = MAX_WORK_PACKAGES) -> set[str]:
        """超过上限时删除最老的已有包；本次刚写入的 keep_id 不参与淘汰。"""
        if len(wps) <= limit:
            return set()
        candidates = [
            (index, wp) for index, wp in enumerate(wps)
            if wp.get("package_id") != keep_id
        ]
        candidates.sort(key=lambda item: cls._work_package_date_rank(item[1], item[0]))
        remove_count = len(wps) - limit
        remove_ids = {
            wp.get("package_id")
            for _, wp in candidates[:remove_count]
            if wp.get("package_id")
        }
        if remove_ids:
            wps[:] = [wp for wp in wps if wp.get("package_id") not in remove_ids]
        return remove_ids

    def save_work_package(self, data):
        with self._lock:
            # 空键护栏：机号+描述均为空的包以 ("","") 为覆盖键，会静默顶掉
            # 前一个同空键包的清单——拒绝入库（上传解析失败的信号，非有效数据）
            if not str(data.get("reg", "")).strip() and not str(data.get("description", "")).strip():
                raise ValueError("工作包机号与描述均缺失，拒绝入库（请检查清单文件格式）")
            db = self._read()
            wps = db.setdefault("work_packages", [])
            if "package_id" not in data:
                data["package_id"] = str(uuid.uuid4())
            # 覆盖键含 date：同一架飞机同一级别可能在不同日期多次定检，
            # 仅 (reg, description) 会让后一次静默覆盖前一次并复用旧 package_id。
            for i, wp in enumerate(wps):
                if (wp.get("reg") == data["reg"]
                        and wp.get("description") == data["description"]
                        and wp.get("date") == data.get("date")):
                    data["package_id"] = wp.get("package_id", data["package_id"])
                    wps[i] = data
                    self._write(db)
                    return data
            wps.append(data)
            self._prune_work_packages(wps, data.get("package_id"))
            self._write(db)
            return data

    @staticmethod
    def _work_package_identity(reg, description):
        def norm(value):
            return " ".join(str(value or "").upper().split())
        return norm(reg), norm(description)

    def find_work_package_identity(self, reg, description):
        """按规范化机号+描述查找同一工作包身份下的全部日期版本。"""
        key = self._work_package_identity(reg, description)
        if not all(key):
            return []
        db = self._read()
        matches = []
        for wp in db.get("work_packages", []):
            if self._work_package_identity(wp.get("reg"), wp.get("description")) == key:
                matches.append(dict(wp))
        return matches

    def replace_work_package_identity(self, reg, description, data):
        """原子删除同身份旧包，并把本次日期版本作为全新工作包一次写入。

        不复用旧 package_id：package_id 是本地工作包主键，日期调整后的包在业务上
        视为新工作包；AMRO 的稳定包号是 REVNR，保存在 aircraft_info.package。
        """
        if not str(reg or "").strip() and not str(description or "").strip():
            raise ValueError("工作包机号与描述均缺失，拒绝入库（请检查清单文件格式）")

        with self._lock:
            matches = self.find_work_package_identity(reg, description)
            remove_ids = {wp.get("package_id") for wp in matches if wp.get("package_id")}

            db = self._read()
            wps = db.setdefault("work_packages", [])
            if remove_ids:
                wps[:] = [wp for wp in wps if wp.get("package_id") not in remove_ids]

            # 即使调用方带入旧 ID，也必须生成新的本地主键。
            data.pop("package_id", None)
            data["package_id"] = str(uuid.uuid4())
            wps.append(data)
            self._prune_work_packages(wps, data["package_id"])
            self._write(db)
            return data

    def get_work_packages(self):
        db = self._read()
        wps = db.get("work_packages", [])
        return sorted(wps, key=lambda x: x.get("date", ""), reverse=False)

    def get_work_package(self, package_id: str) -> dict | None:
        db = self._read()
        for wp in db.get("work_packages", []):
            if wp.get("package_id") == package_id:
                return dict(wp)
        return None

    def delete_work_package(self, package_id: str) -> bool:
        with self._lock:
            db = self._read()
            wps = db.get("work_packages", [])
            new_wps = [w for w in wps if w.get("package_id") != package_id]
            if len(new_wps) == len(wps):
                return False
            db["work_packages"] = new_wps
            self._write(db)
            return True

    # ---------- 库存预警数据库 ----------

    def save_inventory_warning(self, data: dict) -> dict:
        """新增或更新库存预警条目（按 part_number 唯一）。

        合并传入字段，保留已有 id/threshold/name/note；仅回写库存（stock）时
        传入 {"part_number": pn, "stock": value} 即可，不会清掉其他字段。
        """
        with self._lock:
            db = self._read()
            warnings = db.setdefault("inventory_warnings", [])
            pn = str(data.get("part_number", "")).strip().upper()
            if not pn:
                raise ValueError("件号不能为空")
            existing = next(
                (w for w in warnings if w.get("part_number", "").upper() == pn), None
            )
            if existing is not None:
                for k, v in data.items():
                    if k == "part_number":
                        continue
                    existing[k] = v
                self._write(db)
                return dict(existing)
            entry = {
                "id": str(uuid.uuid4()),
                "part_number": pn,
                "name": data.get("name", "") or "",
                "threshold": data.get("threshold", 0.0),
                "stock": data.get("stock", None),
                "note": data.get("note", "") or "",
            }
            warnings.append(entry)
            self._write(db)
            return dict(entry)

    def get_inventory_warnings(self) -> list[dict]:
        db = self._read()
        return sorted(
            (dict(w) for w in db.get("inventory_warnings", [])),
            key=lambda x: x.get("part_number", "").upper(),
        )

    def get_inventory_warning(self, part_number: str) -> dict | None:
        db = self._read()
        pn = str(part_number).strip().upper()
        for w in db.get("inventory_warnings", []):
            if w.get("part_number", "").upper() == pn:
                return dict(w)
        return None

    def delete_inventory_warning(self, part_number: str) -> bool:
        with self._lock:
            db = self._read()
            warnings = db.get("inventory_warnings", [])
            pn = str(part_number).strip().upper()
            new = [w for w in warnings if w.get("part_number", "").upper() != pn]
            if len(new) == len(warnings):
                return False
            db["inventory_warnings"] = new
            self._write(db)
            return True
