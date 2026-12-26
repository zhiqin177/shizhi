"""从产品目录和可独立转交的六份指令生成本地管理页。无网络，无应用依赖。"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEST = ROOT.parent / "outputs/skills/index.html"


def make_page():
    catalog = json.loads((ROOT / "catalog.json").read_text(encoding="utf8"))
    seen = set()
    for skill in catalog["skills"]:
        key = skill["id"]
        if not re.fullmatch("[a-z0-9-]+", key) or key in seen or skill["entry"] != key + "/SKILL.md":
            raise ValueError("重复或不合法的技能标识")
        seen.add(key)
        raw = (ROOT / skill["entry"]).read_text(encoding="utf8")
        blocks = re.findall(r"^```text\n(.*?)\n```$", raw, re.S | re.M)
        if len(blocks) != 1 or "name: " + key + "\n" not in raw or skill["format"] not in catalog["formats"]:
            raise ValueError(key)
        skill["command"] = blocks[0]
        if skill["route"] == "Grok Bot" and len(skill["command"]) > 1000:
            raise ValueError("Grok Bot 指令超过预填上限")
    public = [s for s in catalog["skills"] if s["route"] == "Grok Bot"]
    a = catalog["collection"]
    def first_turn(lines, layout):
        return "\n".join([a["intro"], *lines, a["steps"]["发现变化"], a["modes"]["快讯和深读"],
                         a["rules"], layout, a["tail"]])
    for item in public:
        if (item["recipient_role"] != "资料研究" or "日常主 Bot" not in item["excluded_roles"]
                or item["command"] != first_turn([item["brief"]], item["template"])):
            raise ValueError("指令与配置不一致 " + item["id"])
    combined = first_turn([s["title"] + "。" + s["topic"] for s in public], a["format"])
    if len(combined) > 1000:
        raise ValueError("组合过长")
    data = json.dumps(catalog, ensure_ascii=False).replace("<", "\\u003c")
    html = (ROOT / "manager.template.html").read_text(encoding="utf8")
    if html.count("__CATALOG_DATA__") != 1:
        raise ValueError("管理模板缺少唯一的目录位置")
    DEST.parent.mkdir(exist_ok=True, parents=True)
    DEST.with_name("AI产品经理-分类调研指令.txt").write_text(combined + "\n", encoding="utf8")
    DEST.write_text(html.replace("__CATALOG_DATA__", data), encoding="utf8")


if __name__ == "__main__":
    make_page()
