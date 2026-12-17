#!/usr/bin/env python3
"""Bluebonnet ｜こえと言葉から青空への自動配送

MODE（環境変数）
  dry-run : 集荷して、何を運ぶかを表示するだけ。台帳も青空も変えない
  init    : 今ある荷物をすべて「配送済み」として台帳に記録する。青空には投稿しない
  deliver : 新しい荷物を、古い順に最大 max_per_run 件だけ青空へ運ぶ

原則
  - 公開済みのものだけ（公開されているフィードと公開リポジトリだけを読む）
  - 同じものは二度運ばない（台帳＋自分の最近の投稿の確認）
  - 台帳に初めて出てくる配送元は、自動で init 扱い（いきなり過去分を流さない）
  - 一件投稿するごとに台帳を書く（途中で失敗しても、運んだ分は記録が残る）
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from readers import READERS, fill_nest_item  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCES = os.path.join(ROOT, "sources.json")
LEDGER = os.path.join(ROOT, "ledger.json")
LIMIT_CHARS = 300


def load_json(p, default):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save_ledger(ledger):
    tmp = LEDGER + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(ledger, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, LEDGER)


def compose(src, item):
    head = src["label"]
    title = item["title"].strip() or "（無題）"
    d = item.get("date") or ""
    # 題にもう日付が入っているとき（例「2026-11-05（木）｜…」）は重ねない
    date = f"（{d}）" if d and d not in title else ""
    text = f"{head}\n『{title}』{date}"
    if len(text) > LIMIT_CHARS:
        room = LIMIT_CHARS - len(f"{head}\n『』{date}") - 1
        text = f"{head}\n『{title[:room]}…』{date}"
    return text


def main():
    mode = os.environ.get("MODE", "dry-run")
    cfg = load_json(SOURCES, {})
    max_n = int(cfg.get("max_per_run", 3))
    ledger = load_json(LEDGER, {})
    gh = os.environ.get("GITHUB_TOKEN")

    pending = []   # (src, item)
    for src in cfg.get("sources", []):
        sid = src["id"]
        try:
            items = READERS[src["type"]](src, gh)
        except Exception as e:
            raise RuntimeError(f"[{sid}] 集荷できませんでした：{e}") from e
        if not items:
            raise RuntimeError(f"[{sid}] フィードが空です。初期化・配送を見送ります。")
        seen = set(ledger.get(sid, []))
        first_time = sid not in ledger
        new = [i for i in items if i["key"] and i.get("url") and i["key"] not in seen]
        print(f"[{sid}] {len(items)}件 / 新着 {len(new)}件" + ("（初めての配送元）" if first_time else ""))
        if first_time and mode == "dry-run":
            print(f"[{sid}] 初めての配送元：deliver／init では今ある{len(items)}件を記録だけにする予定。")
            continue
        if mode == "init" and not first_time:
            print(f"[{sid}] すでに台帳にある配送元なので、init では触りません（未配送の新着を消さないため）。")
            continue
        if first_time and mode in ("init", "deliver"):
            ledger[sid] = sorted({i["key"] for i in items})
            if mode == "deliver":
                print(f"[{sid}] 初めての配送元なので、今回は台帳への記録だけにします。")
            continue
        for i in new:
            pending.append((src, i))

    if mode == "init":
        save_ledger(ledger)
        print("init を終えました（初めての配送元だけを台帳に記録）。青空には何も投稿していません。")
        return

    # 新着を本文から補う。読めなかったものは今回は見送り、次回に再試行する
    ok = []
    for src, i in pending:
        if src["type"] == "nest":
            try:
                fill_nest_item(src, i)
            except Exception as e:
                print(f"[{src['id']}] 本文を読めなかったので今回は見送り：{i['key']}：{e}")
                continue
        ok.append((src, i))
    pending = ok
    pending.sort(key=lambda x: (x[1].get("date") or "9999", x[1]["key"]))

    if mode == "dry-run":
        print(f"--- 運ぶ予定（最大{max_n}件）---")
        for src, i in pending[:max_n]:
            print(compose(src, i), "\n  →", i["url"], "\n")
        if len(pending) > max_n:
            print(f"ほか {len(pending) - max_n} 件は次回以降。")
        if not pending:
            print("新着はありません。")
        return

    if mode != "deliver":
        sys.exit(f"MODE が不明です：{mode}")

    if not pending:
        save_ledger(ledger)
        print("新着はありません。何もしません。")
        return

    from sky import Sky
    sky = Sky(os.environ["BSKY_HANDLE"], os.environ["BSKY_APP_PASSWORD"])
    already = sky.recent_link_uris()
    sent = processed = 0
    for src, i in pending:
        if sent >= max_n:
            break
        processed += 1
        sid = src["id"]
        if i["url"] in already:
            print(f"[{sid}] すでに青空にあるので記録だけ：{i['url']}")
        else:
            # カードの絵：記事ごとの絵を先に試し、だめなら源の看板（thumb）
            thumbs = [t for t in (i.get("image"), src.get("thumb")) if t]
            url = sky.post(compose(src, i), {"uri": i["url"], "title": i["title"] or src["label"],
                                             "description": i.get("summary", ""),
                                             "thumb": thumbs})
            print(f"[{sid}] 運びました：{url}")
            already.add(i["url"])
            sent += 1
        ledger.setdefault(sid, [])
        if i["key"] not in ledger[sid]:
            ledger[sid].append(i["key"])
            ledger[sid].sort()
        save_ledger(ledger)
    rest = len(pending) - processed
    print(f"今回 {sent} 件を運びました。" + (f"残り {rest} 件は次回以降。" if rest > 0 else ""))


if __name__ == "__main__":
    main()
