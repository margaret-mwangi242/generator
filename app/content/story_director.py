"""Story director: turns a timed story into acted, shot-by-shot 3D scenes.

For every story scene it decides
  * where each character stands (consistent within the scene),
  * a timeline of actions per character (walk in, talk, listen, react, cheer...),
  * who looks at whom, and which expression they wear,
  * each character's own lip-sync track (narrator lines move no mouths),
  * a list of camera shots that cut with the dialogue.
"""
from __future__ import annotations

import re

GROUP_WORDS = ("everyone", "they ", "the friends", "together", "all of them")
GROUP_ACTIONS = {"dance", "cheer", "laugh", "jump", "clap", "walk", "run", "wave"}
SPEAKING_KEEP = {"wave", "cheer", "jump", "dance", "point", "look_around", "sit", "walk", "run", "laugh", "hug", "clap"}
REACT = {"sad": "curious", "surprised": "surprised", "excited": "excited", "love": "love", "curious": "curious",
         "sleepy": "sleepy", "happy": "happy"}


def positions_for(n: int) -> list[tuple]:
    return {1: [(0.0, 0.0)], 2: [(-0.95, 0.0), (0.95, 0.1)], 3: [(0.0, 0.0), (-1.85, 0.3), (1.85, 0.3)]}.get(
        n, [(-0.9, 0.0), (0.9, 0.0), (-2.6, 0.45), (2.6, 0.45)][:max(1, n)])


def _mentions(text: str, name: str) -> bool:
    return re.search(r"\b" + re.escape(name) + r"\b", text) is not None


def direct_scene(scene: dict, tl_scene: dict, tl_lines: list[dict], cast: list[dict]) -> dict:
    """Return {'cast_ids','positions','segments':{cid:[...]},'speech':{cid:[...]},'shots':[...]} (scene-local seconds)."""
    S = tl_scene["start"]
    D = tl_scene["duration"]
    names = {c["id"]: c["name"] for c in cast}
    hero = cast[0]["id"]
    ids = [hero] + [c for c in scene.get("cast", []) if c != hero]
    for l in tl_lines:
        if l["speaker"] not in ("narrator",) and l["speaker"] not in ids:
            ids.append(l["speaker"])
    ids = ids[:4]
    pos = positions_for(len(ids))
    idx = {cid: i for i, cid in enumerate(ids)}
    segs: dict[str, list] = {cid: [] for cid in ids}
    speech: dict[str, list] = {cid: [] for cid in ids}

    # who walks in during this scene? (narrator: "... named Gigi appeared" with action 'enter')
    entering = {}
    for l in tl_lines:
        if l["speaker"] == "narrator" and l.get("action") == "enter":
            who = next((c for c in ids[1:] if _mentions(l["text"], names.get(c, "#"))), None)
            if who is None and l is tl_lines[0]:
                who = hero
            if who and who not in entering:
                entering[who] = l
    last_speaker = hero
    for k, l in enumerate(tl_lines):
        ls = l["start"] - S
        nxt = (tl_lines[k + 1]["start"] - S) if k + 1 < len(tl_lines) else D
        start = 0.0 if k == 0 else ls - 0.15
        emo = l.get("emotion", "happy")
        act = l.get("action") or "idle"
        if l["speaker"] == "narrator":
            low = l["text"].lower()
            subject = next((c for c in ids if c != hero and _mentions(l["text"], names.get(c, "#"))), hero)
            group = any(g in low for g in GROUP_WORDS) and act in GROUP_ACTIONS
            for cid in ids:
                if cid in entering and entering[cid] is l:
                    i = idx[cid]
                    side = -1 if pos[i][0] <= 0 else 1
                    segs[cid].append({"start": 0.0 if k == 0 else start, "end": nxt, "action": "enter", "expression": emo,
                                      "path": [[pos[i][0] + side * 3.4, pos[i][1] + 1.2], list(pos[i])],
                                      "delay": max(0.0, ls - (0.0 if k == 0 else start))})
                elif group or cid == subject:
                    segs[cid].append({"start": start, "end": nxt, "action": act if act else "idle", "expression": emo})
                else:
                    segs[cid].append({"start": start, "end": nxt, "action": "idle", "expression": REACT.get(emo, "happy"),
                                      "look": list(pos[idx[subject]])})
        else:
            spk = l["speaker"]
            sa = act if act in SPEAKING_KEEP else "talk"
            for cid in ids:
                if cid == spk:
                    segs[cid].append({"start": start, "end": nxt, "action": sa, "expression": emo,
                                      "look": list(pos[idx[last_speaker]]) if last_speaker != spk and sa == "talk" else None})
                else:
                    segs[cid].append({"start": start, "end": nxt, "action": "idle", "expression": REACT.get(emo, "happy"),
                                      "look": list(pos[idx[spk]])})
            vis = [{"t": round(ls + v["t"], 3), "d": v["d"], "v": v["v"]} for v in l.get("visemes", [])]
            speech[spk].append({"start": round(ls, 3), "end": round(ls + l["speech"], 3), "syllables": l["syllables"],
                                **({"visemes": vis} if vis else {})})
            last_speaker = spk
    # characters that enter later stay off-stage until then
    for cid, l in entering.items():
        first = segs[cid][0] if segs[cid] else None
        if first and first["action"] != "enter":
            i = idx[cid]
            side = -1 if pos[i][0] <= 0 else 1
            segs[cid] = [s for s in segs[cid] if s["start"] >= l["start"] - S - 0.2]
            segs[cid].insert(0, {"start": 0.0, "end": l["end"] - S + 1.0, "action": "enter", "expression": "happy",
                                 "path": [[pos[i][0] + side * 3.4, pos[i][1] + 1.2], list(pos[i])],
                                 "delay": max(0.0, l["start"] - S)})
    for cid in ids:
        if not segs[cid]:
            segs[cid] = [{"start": 0.0, "end": D, "action": "idle", "expression": "happy"}]
        segs[cid][0]["start"] = 0.0
    shots = _shots(tl_lines, S, D, ids, idx, hero)
    return {"cast_ids": ids, "positions": pos, "segments": segs, "speech": speech, "shots": shots}


def _shots(tl_lines, S, D, ids, idx, hero) -> list[dict]:
    shots = []
    first_line = tl_lines[0]["start"] - S if tl_lines else D
    shots.append({"start": 0.0, "end": max(1.2, first_line), "shot": "wide", "move": "dolly_in", "focus": None})
    dialog_n = 0
    narr_n = 0
    narr_moves = [("medium", "orbit"), ("wide", "pan_right"), ("medium", "crane_up"), ("wide", "pan_left"), ("low", "dolly_in")]
    for k, l in enumerate(tl_lines):
        ls = l["start"] - S - 0.1
        le = (tl_lines[k + 1]["start"] - S - 0.1) if k + 1 < len(tl_lines) else D
        if l["speaker"] == "narrator":
            if l.get("action") in ("walk", "run", "enter"):
                shot, move = "wide", "pan_right" if narr_n % 2 else "pan_left"
            else:
                shot, move = narr_moves[narr_n % len(narr_moves)]
            focus = None
            narr_n += 1
        else:
            spk = idx.get(l["speaker"], 0)
            others = [i for i in range(len(ids)) if i != spk]
            if l.get("action") in ("jump", "cheer", "dance"):
                shot, move, focus = "medium", "static", None      # leaping characters leave a close-up frame
            elif dialog_n % 3 == 2 and others:
                shot, move, focus = "two", "static", [spk, others[0]]
            else:
                shot, move, focus = "close", ("dolly_in" if dialog_n % 2 else "static"), [spk]
            dialog_n += 1
        cur = {"start": max(0.0, ls), "end": le, "shot": shot, "move": move, "focus": focus}
        prev = shots[-1]
        if (prev["shot"], prev["focus"]) == (cur["shot"], cur["focus"]):
            prev["end"] = le                       # same framing: keep rolling, no cut
        elif cur["end"] - cur["start"] < 1.2:
            prev["end"] = le                       # too short to cut to
        else:
            prev["end"] = cur["start"]
            shots.append(cur)
    shots[-1]["end"] = D + 2.0                     # cover the transition handle
    return shots
