"""YouTube preparation: metadata generation and OPTIONAL upload.

Uploading needs the user's own Google Cloud OAuth client (free) and the
google-api-python-client package. Nothing is uploaded unless the user sets that
up and presses Upload. See documentation/YOUTUBE.md.
"""
from __future__ import annotations

from pathlib import Path

from app.core import library
from app.core.config import CONFIG_DIR
from .lyrics import lyrics_to_text

CLIENT_SECRET = CONFIG_DIR / "youtube" / "client_secret.json"
TOKEN_FILE = CONFIG_DIR / "youtube" / "token.json"

CATEGORY_IDS = {"education": "27", "film": "1", "music": "10", "entertainment": "24"}
EDUCATIONAL = {"counting", "alphabet", "colors", "shapes", "good_habits", "educational", "animal"}


def build_metadata(project: dict, duration: float, aspect: str) -> dict:
    lyrics = project.get("lyrics") or {}
    sb = project.get("storyboard") or {}
    category = sb.get("category") or project["settings"].get("category", "")
    title = lyrics.get("title") or project.get("title") or "New Song"
    chars = [library.character(c) for c in sb.get("characters", [])]
    chars = [c for c in chars if c]
    env = library.environment(sb.get("environment", "")) or {}
    is_short = aspect == "9:16" and duration <= 180
    yt_title = f"{title} | Nursery Rhymes & Kids Songs"
    if is_short:
        yt_title = f"{title} #Shorts"
    yt_title = yt_title[:100]
    names = ", ".join(c["name"] for c in chars)
    desc = [f"{title} - an original sing-along song for little ones!", ""]
    if names:
        desc.append(f"Starring {names} in the {env.get('name', 'colorful world')}.")
    desc += ["", "LYRICS", lyrics_to_text(lyrics).strip() if lyrics else "", "",
             "This song, its music and its 3D characters are original works.",
             "Made for kids. Sing along, dance along and have fun!"]
    if is_short:
        desc.append("#Shorts")
    tags = ["nursery rhymes", "kids songs", "children songs", "toddler songs", "preschool", "sing along",
            "3d animation for kids", "original kids song", title.lower()]
    tags += [c["noun"] for c in chars] + [c["name"].lower() for c in chars]
    if category and category != "auto":
        tags.append(category.replace("_", " ") + " song")
    if env:
        tags.append(env["name"].lower())
    seen, uniq = set(), []
    for t in tags:
        if t and t not in seen and sum(len(x) for x in uniq) + len(t) < 450:
            seen.add(t)
            uniq.append(t)
    keywords = [t for t in uniq[:12]]
    playlist = {"counting": "Learning Songs: Numbers", "alphabet": "Learning Songs: ABC", "colors": "Learning Songs: Colors",
                "shapes": "Learning Songs: Shapes", "bedtime": "Bedtime Songs & Lullabies", "good_habits": "Good Habits Songs",
                "dance": "Dance & Move Songs", "good_morning": "Morning Songs", "story": "Story Songs",
                "animal": "Animal Songs"}.get(category, "Nursery Rhymes")
    if project.get("series"):
        playlist = project["series"]["name"]
    if project["settings"].get("vocal_mode") == "singing_style":
        desc.append("Vocals: computer voice pitch-matched to the melody (singing-style).")
    if project["settings"].get("vocal_mode") == "openutau":
        desc.append("Vocal: Chiaki")      # required credit (Chiaki voicebank terms)
    return {"title": yt_title, "description": "\n".join(desc)[:4900], "tags": uniq,
            "category_id": CATEGORY_IDS["education"] if category in EDUCATIONAL else CATEGORY_IDS["film"],
            "made_for_kids": True, "privacy": "private", "is_short": is_short, "suggested_keywords": keywords,
            "suggested_playlist": playlist, "audience": "Made for kids (COPPA)",
            "language": project["settings"].get("language", "en")}


def upload_status() -> dict:
    try:
        import googleapiclient  # noqa: F401
        lib = True
    except ImportError:
        lib = False
    return {"library_installed": lib, "client_secret": CLIENT_SECRET.exists(), "authorized": TOKEN_FILE.exists(),
            "ready": lib and CLIENT_SECRET.exists(),
            "help": "See documentation/YOUTUBE.md. Uploading is optional and uses your own free Google API credentials."}


def upload(video: Path, thumbnail: Path | None, meta: dict, log=print) -> dict:
    """Upload as PRIVATE. Requires the optional google libraries and the user's OAuth client."""
    st = upload_status()
    if not st["ready"]:
        raise RuntimeError("YouTube upload is not configured. " + st["help"])
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    scopes = ["https://www.googleapis.com/auth/youtube.upload"]
    creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), scopes) if TOKEN_FILE.exists() else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), scopes)
            creds = flow.run_local_server(port=0)
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    yt = build("youtube", "v3", credentials=creds)
    body = {"snippet": {"title": meta["title"], "description": meta["description"], "tags": meta["tags"],
                        "categoryId": meta["category_id"]},
            "status": {"privacyStatus": meta.get("privacy", "private"), "selfDeclaredMadeForKids": True}}
    req = yt.videos().insert(part="snippet,status", body=body, media_body=MediaFileUpload(str(video), resumable=True))
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            log(f"Upload {int(status.progress() * 100)}%")
    vid = resp["id"]
    if thumbnail and thumbnail.exists():
        try:
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumbnail))).execute()
        except Exception as exc:  # custom thumbnails need a verified channel
            log(f"Thumbnail not set: {exc}")
    return {"video_id": vid, "url": f"https://youtu.be/{vid}"}


def build_story_metadata(project: dict, duration: float, aspect: str) -> dict:
    """YouTube data for a story video: summary, moral, cast, chapters, playlist suggestion."""
    story = project.get("story") or {}
    title = story.get("title") or project.get("title") or "A New Story"
    is_short = aspect == "9:16" and duration <= 180
    cast = story.get("cast", [])
    names = ", ".join(c["name"] for c in cast[:5])
    tl = project.get("timeline") or {}
    chapters = []
    if tl.get("scenes") and duration >= 60:
        chapters.append("0:00 Title")
        last = 0
        for i, sc in enumerate(story.get("scenes", [])):
            t = int(tl["scenes"][i]["start"]) if i < len(tl["scenes"]) else 0
            if t - last >= 30 and sc.get("title"):           # YouTube chapters must be >= 10 s apart
                chapters.append(f"{t // 60}:{t % 60:02d} {sc['title']}")
                last = t
    desc = [f"{title} - an original animated story for children.", "", story.get("description", ""), "",
            f"Lesson: {story.get('moral', '')}", f"Characters: {names}", ""]
    if len(chapters) >= 3:
        desc += ["Chapters:"] + chapters + [""]
    desc += ["This story, its characters, music and animation are original works.", "Made for kids."]
    if is_short:
        desc.append("#Shorts")
    tags = ["kids stories", "bedtime stories", "animated stories for kids", "3d animation for kids", "moral stories",
            "story for toddlers", "preschool", title.lower()] + [c["name"].lower() for c in cast[:4]]
    plot = story.get("plot", "")
    playlist = {"brave_night": "Bedtime Stories", "sharing": "Kindness & Sharing Stories",
                "new_friend": "Friendship Stories", "lost_home": "Animal Adventure Stories",
                "lost_item": "Animal Adventure Stories", "surprise": "Celebration Stories",
                "explorer": "Adventure Stories"}.get(plot, "Animated Stories")
    if project.get("series"):
        playlist = project["series"]["name"]
        desc.insert(1, f"Episode {project['series']['episode']} of {project['series']['name']}.")
    yt_title = (f"{title} #Shorts" if is_short else f"{title} | Animated Story for Kids")[:100]
    return {"title": yt_title, "description": "\n".join(desc)[:4900], "tags": list(dict.fromkeys(tags)),
            "category_id": CATEGORY_IDS["film"], "made_for_kids": True, "privacy": "private", "is_short": is_short,
            "suggested_keywords": tags[:10], "suggested_playlist": playlist, "audience": "Made for kids (COPPA)",
            "language": project["settings"].get("language", "en")}
