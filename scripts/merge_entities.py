#!/usr/bin/env python3
"""Plan B entity consolidation & parent_company tagging for VentureAtlas.

- Focused AI startups/unicorns: consolidate official model/version/feature cards into one canonical company entity
  while preserving each merged item in `products_json` and recording `project_redirects`.
- Mega tech giants: keep cross-sector product lines separate, tag `parent_company`, and merge same-product versions.
- Strict safety guard: never merge third-party community/ecosystem tools into an official company.

Usage:
  python3 scripts/merge_entities.py --dry-run
  python3 scripts/merge_entities.py --apply
"""
import argparse
import json
import re
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import radar  # noqa: E402

# Focused companies: all official product/version cards merge into one canonical company entity
FOCUSED_COMPANIES = [
    {
        "canonical_name": "月之暗面 (Kimi)",
        "entity_type": "创业团队",
        "market": "中国",
        "match": re.compile(r"^(kimi\b|月之暗面|moonshot)", re.I),
        "exclude": re.compile(r"(第三方|插件市场|社区|clawhub)", re.I),
    },
    {
        "canonical_name": "MiniMax",
        "entity_type": "创业团队",
        "market": "中国",
        "match": re.compile(r"^(minimax\b|海螺\s*ai)", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
    {
        "canonical_name": "宇树科技",
        "entity_type": "创业团队",
        "market": "中国",
        "match": re.compile(r"^(宇树|unitree)", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
    {
        "canonical_name": "智元机器人",
        "entity_type": "创业团队",
        "market": "中国",
        "match": re.compile(r"^(智元|agibot)", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
    {
        "canonical_name": "DeepSeek",
        "entity_type": "创业团队",
        "market": "中国",
        "match": re.compile(r"^deepseek(\s|$|-|v\d|r\d)", re.I),
        "exclude": re.compile(r"(tui|bot|wrapper|client|proxy|插件|开源社区)", re.I),
    },
    {
        "canonical_name": "智谱 AI",
        "entity_type": "创业团队",
        "market": "中国",
        "match": re.compile(r"^(智谱|glm-?\d|autoglm)", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
    {
        "canonical_name": "商汤科技",
        "entity_type": "大厂新品",
        "market": "中国",
        "match": re.compile(r"^(商汤|sensenova)", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
    {
        "canonical_name": "银河通用",
        "entity_type": "创业团队",
        "market": "中国",
        "match": re.compile(r"^(银河通用|galbot)", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
    {
        "canonical_name": "星海图",
        "entity_type": "创业团队",
        "market": "中国",
        "match": re.compile(r"^(星海图|galaxea)", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
    {
        "canonical_name": "众擎机器人",
        "entity_type": "创业团队",
        "market": "中国",
        "match": re.compile(r"^(众擎|engineai)", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
    {
        "canonical_name": "Physical Intelligence",
        "entity_type": "创业团队",
        "market": "美国",
        "match": re.compile(r"^physical intelligence", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
    {
        "canonical_name": "Figure",
        "entity_type": "创业团队",
        "market": "美国",
        "match": re.compile(r"^figure(\s+\d|\s+ai|\s+helix|$)", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
    {
        "canonical_name": "Mistral AI",
        "entity_type": "创业团队",
        "market": "海外其他",
        "match": re.compile(r"^(mistral\b|voxtral|codestral|devstral|ministral)", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
    {
        "canonical_name": "Perplexity",
        "entity_type": "创业团队",
        "market": "美国",
        "match": re.compile(r"^perplexity(\b|\s)", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
    {
        "canonical_name": "Runway",
        "entity_type": "创业团队",
        "market": "美国",
        "match": re.compile(r"^runway(\s|$|gen-?\d)", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
    {
        "canonical_name": "ElevenLabs",
        "entity_type": "创业团队",
        "market": "美国",
        "match": re.compile(r"^elevenlabs(\b|\s)", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
    {
        "canonical_name": "xAI",
        "entity_type": "创业团队",
        "market": "美国",
        "match": re.compile(r"^(xai\b|grok(\s|$|-|\d))", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
    {
        "canonical_name": "Waymo",
        "entity_type": "大厂新品",
        "market": "美国",
        "match": re.compile(r"^waymo(\b|\s)", re.I),
        "exclude": re.compile(r"^\b$", re.I),
    },
]

# Mega tech giants: tag parent_company on official product lines (never tag 3rd-party open-source tools)
GIANT_PARENT_RULES = [
    ("Google", re.compile(r"^(google\b|gemini\b|deepmind\b|android\s+xr|notebooklm)", re.I)),
    ("Apple", re.compile(r"^(apple\b|苹果|airpods|siri\b|国行\s*apple|iphone\s+siri)", re.I)),
    ("Meta", re.compile(r"^(meta\b|ray-ban\s+meta|llama\s*\d)", re.I)),
    ("OpenAI", re.compile(r"^(openai\b|chatgpt\b|sora\b|codex\b)", re.I)),
    ("Anthropic", re.compile(r"^(anthropic\b|claude\b)", re.I)),
    ("字节跳动", re.compile(r"^(字节|豆包|即梦|扣子|coze\b|seedance|seedream|trae\b)", re.I)),
    ("阿里巴巴", re.compile(r"^(阿里|千问|通义|夸克|qwen|wan\s*\d|钉钉)", re.I)),
    ("腾讯", re.compile(r"^(腾讯|混元|元宝|ima\b|workbuddy)", re.I)),
    ("华为", re.compile(r"^(华为|鸿蒙小艺|盘古|乾崑)", re.I)),
    ("小鹏", re.compile(r"^(小鹏)", re.I)),
    ("特斯拉", re.compile(r"^(tesla\b|特斯拉)", re.I)),
    ("Microsoft", re.compile(r"^(microsoft\b|微软|copilot\b|github\s+copilot)", re.I)),
    ("Amazon", re.compile(r"^(amazon\b|亚马逊|aws\b|alexa\+)", re.I)),
    ("NVIDIA", re.compile(r"^(nvidia\b|英伟达|cosmos\b|gr00t|isaac\b)", re.I)),
    ("大疆", re.compile(r"^(大疆|dji\b)", re.I)),
]

# Same-product version consolidation rules within tech giants
GIANT_PRODUCT_MERGES = [
    ("特斯拉 FSD", "特斯拉", re.compile(r"^(特斯拉|tesla)\s*fsd", re.I)),
    ("Tesla Robotaxi / Cybercab", "特斯拉", re.compile(r"^(特斯拉|tesla)\s*(robotaxi|cybercab)", re.I)),
    ("千问 AI 眼镜", "阿里巴巴", re.compile(r"^千问\s*ai\s*眼镜", re.I)),
    ("Apple HomeView", "Apple", re.compile(r"^(apple|苹果)\s*homeview", re.I)),
    ("豆包工作", "字节跳动", re.compile(r"^豆包工作", re.I)),
    ("Meta 智能眼镜", "Meta", re.compile(r"^(meta\s*(无摄像头)?智能眼镜|meta\s*ai\s*眼镜|ray-ban\s*meta)", re.I)),
    ("Meta Muse", "Meta", re.compile(r"^meta\s*muse", re.I)),
    ("Google 智能眼镜", "Google", re.compile(r"^google\s*(android\s*xr|音频)?智能?眼镜", re.I)),
    ("小鹏 IRON", "小鹏", re.compile(r"^小鹏\s*iron", re.I)),
]


def _is_third_party_tool(name, entity_type, canonical_url, lead):
    """Guard against merging independent community/third-party tools into official companies."""
    if entity_type == "开源项目" and canonical_url and "github.com/" in canonical_url.lower():
        # Official orgs are safe; unknown personal repos are third-party
        official_orgs = (
            "github.com/moonshotai/", "github.com/minimax-ai/", "github.com/unitreerobotics/",
            "github.com/agibottech/", "github.com/deepseek-ai/", "github.com/thudm/",
            "github.com/zai-org/", "github.com/sensetime/", "github.com/openai/",
            "github.com/anthropics/", "github.com/google/", "github.com/meta-llama/",
            "github.com/facebookresearch/", "github.com/qwenlm/", "github.com/bytedance/",
            "github.com/tencent/", "github.com/mistralai/", "github.com/nvidia/",
        )
        if not any(canonical_url.lower().startswith("https://" + o) or canonical_url.lower().startswith("http://" + o) for o in official_orgs):
            return True
    # Names with explicit third-party partner prefix like "Uber ChatGPT Work" or "Ode with Anthropic"
    if re.search(r"(×|\bfor\s+apple\s+watch|\breflect\b|-replay\b|-merge-queue\b|\bwrapper\b)", name, re.I):
        return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "var" / "radar.sqlite3"))
    ap.add_argument("--apply", action="store_true", help="Apply merges (default is dry-run)")
    args = ap.parse_args()

    db_path = Path(args.db)
    if args.apply:
        bak = db_path.with_suffix(".sqlite3.bak-pre-merge")
        if not bak.exists():
            shutil.copy2(db_path, bak)
            print(f"[backup] Created {bak}")

    db = sqlite3.connect(str(db_path))
    radar.ensure_schema(db)

    rows = db.execute(
        """SELECT p.id, p.name, p.entity_type, p.market, p.canonical_url, p.lead,
                  (SELECT COUNT(*) FROM signals s WHERE s.project_id=p.id) AS sig_cnt,
                  (SELECT COUNT(*) FROM signals s WHERE s.project_id=p.id AND s.funding_json IS NOT NULL) AS fund_cnt
           FROM projects p WHERE p.is_baseline=0"""
    ).fetchall()

    merged_ids = set()
    total_merges = 0
    total_parent_tags = 0

    print("=== 1. Focused Company Consolidation ===")
    for rule in FOCUSED_COMPANIES:
        matches = []
        for r in rows:
            pid, name, ent, mkt, canon, lead, sig_cnt, fund_cnt = r
            if pid in merged_ids:
                continue
            if rule["match"].search(name) and not rule["exclude"].search(name):
                if _is_third_party_tool(name, ent, canon, lead):
                    continue
                matches.append(r)
        if len(matches) <= 1:
            continue
        # Pick best target: prefer exact canonical name, then most funding, then most signals
        matches.sort(key=lambda x: (
            0 if x[1].lower() == rule["canonical_name"].lower() else 1,
            -x[7], -x[6], len(x[1]),
        ))
        target = matches[0]
        sources = matches[1:]
        print(f"  [{rule['canonical_name']}] target={target[1]} ({target[0]}) <- {[s[1] for s in sources]}")
        if args.apply:
            # Rename target to canonical_name & normalize entity_type/market
            old_target_name = target[1]
            if old_target_name != rule["canonical_name"]:
                with db:
                    t_ali = json.loads(db.execute("SELECT aliases_json FROM projects WHERE id=?", (target[0],)).fetchone()[0] or "[]")
                    t_prods = json.loads(db.execute("SELECT products_json FROM projects WHERE id=?", (target[0],)).fetchone()[0] or "[]")
                    if old_target_name not in t_ali:
                        t_ali.append(old_target_name)
                    if old_target_name.lower() != rule["canonical_name"].lower() and old_target_name not in t_prods:
                        t_prods.append(old_target_name)
                    db.execute(
                        "UPDATE projects SET name=?, entity_type=?, market=?, aliases_json=?, products_json=? WHERE id=?",
                        (rule["canonical_name"], rule["entity_type"], rule["market"], radar.dump_json(t_ali), radar.dump_json(t_prods), target[0]),
                    )
            for s in sources:
                radar.merge_project_into(db, s[0], target[0], product_label=s[1])
                merged_ids.add(s[0])
                total_merges += 1
        else:
            for s in sources:
                merged_ids.add(s[0])
                total_merges += 1

    print("\n=== 2. Giant Same-Product Version Merges ===")
    for canon_prod, parent_co, rx in GIANT_PRODUCT_MERGES:
        matches = []
        for r in rows:
            pid, name, ent, mkt, canon, lead, sig_cnt, fund_cnt = r
            if pid in merged_ids:
                continue
            if rx.search(name) and not _is_third_party_tool(name, ent, canon, lead):
                matches.append(r)
        if len(matches) <= 1:
            continue
        matches.sort(key=lambda x: (-x[6], len(x[1])))
        target = matches[0]
        sources = matches[1:]
        print(f"  [{parent_co} / {canon_prod}] target={target[1]} ({target[0]}) <- {[s[1] for s in sources]}")
        if args.apply:
            with db:
                db.execute("UPDATE projects SET name=?, parent_company=? WHERE id=?", (canon_prod, parent_co, target[0]))
            for s in sources:
                radar.merge_project_into(db, s[0], target[0], product_label=s[1], parent_company=parent_co)
                merged_ids.add(s[0])
                total_merges += 1
        else:
            for s in sources:
                merged_ids.add(s[0])
                total_merges += 1

    print("\n=== 3. Tag parent_company on Remaining Giant Product Lines ===")
    remaining = db.execute(
        "SELECT id, name, entity_type, canonical_url, lead, COALESCE(parent_company, '') FROM projects WHERE is_baseline=0"
    ).fetchall()
    parent_counts = {}
    for pid, name, ent, canon, lead, cur_parent in remaining:
        if pid in merged_ids or cur_parent:
            continue
        if _is_third_party_tool(name, ent, canon, lead):
            continue
        if ent == "开源项目" and not re.search(r"^(google|meta|apple|openai|anthropic|阿里|腾讯|字节|华为|nvidia|qwen|llama|混元|豆包|千问)", name, re.I):
            continue
        for parent_co, rx in GIANT_PARENT_RULES:
            if rx.search(name):
                parent_counts[parent_co] = parent_counts.get(parent_co, 0) + 1
                total_parent_tags += 1
                if args.apply:
                    with db:
                        db.execute("UPDATE projects SET parent_company=? WHERE id=?", (parent_co, pid))
                break
    for k, v in sorted(parent_counts.items(), key=lambda kv: -kv[1]):
        print(f"  parent_company={k}: {v} product lines")

    mode_lbl = "APPLIED" if args.apply else "DRY-RUN"
    print(f"\n[{mode_lbl}] total_merges={total_merges}, total_parent_tags={total_parent_tags}")


if __name__ == "__main__":
    main()
