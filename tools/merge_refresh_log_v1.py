"""週次の2つの処理（derived-refresh / baba-data-refresh）が共有する記録
docs/data/derived_refresh_v1.json を、保存の直前に「最新の記録」へ自分の分だけ
書き戻すための小さな道具。JSON の文字を git にまぜさせない（衝突させない）ため。

使い方: python3 tools/merge_refresh_log_v1.py MINE LOG id1,id2,... [--top]
  MINE  : この処理が作った記録（一時保存したもの）
  LOG   : 最新の記録（main のもの）。ここへ上書きする
  ids   : この処理が受け持つ job の id。これ以外の job は LOG のまま残す
  --top : generated_at / data_through も MINE の値にする
"""
import json
import sys
from pathlib import Path


def merge(upstream, mine, ids, top=False):
    out = dict(upstream) if upstream else {"version": 1, "jobs": []}
    mine_jobs = {j.get("id"): j for j in mine.get("jobs", [])}
    jobs, seen = [], set()
    for j in out.get("jobs", []):
        jid = j.get("id")
        if jid in ids and jid in mine_jobs:
            jobs.append(mine_jobs[jid]); seen.add(jid)
        else:
            jobs.append(j)
    for jid, j in mine_jobs.items():
        if jid in ids and jid not in seen:
            jobs.append(j)
    out["jobs"] = jobs
    out.setdefault("version", mine.get("version", 1))
    for k in ("generated_at", "data_through"):
        if k in mine and (top or k not in out):
            out[k] = mine[k]
    return out


def main(argv):
    top = "--top" in argv
    args = [a for a in argv if a != "--top"]
    mine_p, log_p, ids = Path(args[0]), Path(args[1]), {x for x in args[2].split(",") if x}
    mine = json.loads(mine_p.read_text(encoding="utf-8"))
    up = json.loads(log_p.read_text(encoding="utf-8")) if log_p.exists() else None
    log_p.write_text(json.dumps(merge(up, mine, ids, top), ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
