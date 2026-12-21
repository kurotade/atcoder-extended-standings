"""AtCoderの順位表を公開用の最小限のデータに変換する。"""
import argparse
import getpass
import json
import os
import re
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "site" / "data" / "standings.json"
CATALOG = "https://kenkoooo.com/atcoder/resources/contests.json"
JST = timezone(timedelta(hours=9))

# 通常の AHC 以外で取得対象にするコンテスト。
EXTRA_CONTEST_IDS = {
	"toyota2023summer-final",
	"toyota2023summer-final-open",
	"newjudge-2308-heuristic",
	"toyota-hc-2023spring",
	"future-contest-2023-final",
	"future-contest-2022-final",
	"future-contest-2022-qual",
	"future-contest-2021-final",
	"future-contest-2021-qual",
	"intro-heuristics",
	"ahc_genai_test_2026",
	"awtf2026heuristic",
	"awtf2025heuristic",
	"rcl-contest-2021-long",
	"ajo2026heuristic-final",
	"future-contest-2027-final",
}


def select_contests(catalog, now, ids=None):
	return sorted(
		(c for c in catalog
		 if (re.fullmatch(r"ahc[0-9]+", c["id"]) or c["id"] in EXTRA_CONTEST_IDS)
		 and c["start_epoch_second"] + c["duration_second"] <= now
		 and (not ids or c["id"] in ids)),
		key=lambda c: c["start_epoch_second"], reverse=True,
	)


def extract_rows(payload, start, limit):
	entries = payload.get("StandingsData")
	if not isinstance(entries, list):
		raise ValueError("StandingsData が存在しません")
	rows = []
	seen = set()
	for entry in sorted(entries, key=lambda x: x.get("Rank", 0)):
		user = entry.get("UserScreenName")
		rank = entry.get("Rank")
		total = entry.get("TotalResult") or {}
		score = total.get("Score")
		if not user or user in seen or not isinstance(rank, int) or rank <= 0:
			continue
		if not isinstance(score, int) or isinstance(score, bool):
			continue
		elapsed = total.get("Elapsed")
		date = None
		if isinstance(elapsed, int) and elapsed > 0:
			try:
				date = datetime.fromtimestamp(start + elapsed // 10**9, JST).isoformat()
			except (ValueError, OverflowError, OSError):
				pass
		seen.add(user)
		rows.append({
			"rank": rank,
			"user": user,
			"score100": str(score),
			"elapsed_ns": str(elapsed) if isinstance(elapsed, int) else None,
			"estimated_at": date,
		})
		if len(rows) >= limit:
			break
	return rows


class Fetcher:
	def __init__(self, cookie):
		self.session = requests.Session()
		self.session.headers.update({"User-Agent": "AtCoder-Extended-Standings/1.0"})
		self.session.cookies.set("REVEL_SESSION", cookie, domain="atcoder.jp", path="/")
		self.last_request = None

	def get(self, url, params=None):
		if self.last_request is not None:
			time.sleep(max(0, 2 - (time.monotonic() - self.last_request)))
		response = self.session.get(url, params=params, timeout=30, allow_redirects=False)
		self.last_request = time.monotonic()
		return response

	def standings(self, contest_id):
		base = f"https://atcoder.jp/contests/{contest_id}/standings/"
		response = self.get(base + "extended/json/", {"showAllUsers": "true"})
		source = "extended"
		if response.status_code in (404, 410):
			response = self.get(base + "json/")
			source = "official"
		if response.status_code != 200:
			raise RuntimeError(f"{contest_id}: HTTP {response.status_code} ({source})")
		try:
			payload = response.json()
		except ValueError:
			raise RuntimeError(f"{contest_id}: JSONではありません。認証状態を確認してください") from None
		if not isinstance(payload, dict) or not isinstance(payload.get("StandingsData"), list):
			raise RuntimeError(f"{contest_id}: 順位表の形式が不正です")
		return source, payload


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("--limit", type=int, default=100)
	parser.add_argument("--contest", action="append", help="対象IDを限定（複数指定可）")
	args = parser.parse_args()
	if args.limit <= 0:
		parser.error("--limit は正の整数にしてください")
	cookie = os.environ.get("ATCODER_SESSION", "").strip()
	if not cookie and sys.stdin.isatty():
		cookie = getpass.getpass("REVEL_SESSION: ").strip()
	if not cookie:
		parser.error("ATCODER_SESSION が設定されていません")
	response = requests.get(CATALOG, timeout=30)
	response.raise_for_status()
	catalog = response.json()
	contests = select_contests(catalog, time.time(), args.contest)
	if not contests:
		raise RuntimeError("対象コンテストがありません")
	if args.contest and set(args.contest) != {c["id"] for c in contests}:
		raise RuntimeError("存在しない、または開催中のコンテストが指定されています")
	existing = {}
	if args.contest and OUTPUT.exists():
		existing = {c["id"]: c for c in json.loads(OUTPUT.read_text(encoding="utf-8"))["contests"]}
	fetcher = Fetcher(cookie)
	for c in contests:
		cid = c["id"]
		source, payload = fetcher.standings(cid)
		rows = extract_rows(payload, c["start_epoch_second"], args.limit)
		existing[cid] = {
			"id": cid,
			"title": c["title"],
			"start": datetime.fromtimestamp(c["start_epoch_second"], JST).isoformat(),
			"source": source,
			"fetched_at": datetime.now(JST).isoformat(timespec="seconds"),
			"rows": rows,
		}
		print(f"{cid}: {source}, {len(rows)} users", flush=True)
	result = {
		"updated_at": datetime.now(JST).isoformat(timespec="seconds"),
		"contests": sorted(existing.values(), key=lambda c: c["start"], reverse=True),
	}
	OUTPUT.parent.mkdir(parents=True, exist_ok=True)
	tmp = OUTPUT.with_suffix(".tmp")
	tmp.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
	tmp.replace(OUTPUT)


if __name__ == "__main__":
	main()
