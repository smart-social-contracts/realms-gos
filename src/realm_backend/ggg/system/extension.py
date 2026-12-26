from ic_python_db import String

from core.db import Json, Row


class Extension(Row):
    __alias__ = "id"
    __version__ = 2  # 2: package
    id = String()  # name
    version = String(default="")
    status = String(default="installed")
    operations = Json([])
    access = Json({"profiles": ["member"], "departments": []})
    sidebar = Json({})
    manifest = Json({})
    source = String(default="")
    package = Json({})  # {url, checksum} of an extension installed by them; {} from the realm's file registry

    @classmethod
    def migrate(cls, obj, from_version, to_version):
        obj.setdefault("package", {})  # a Json field a stored row lacks would read as the text of its default
        return obj
