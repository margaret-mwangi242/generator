# YouTube preparation and optional upload

GENERATOR always prepares YouTube data for every finished video. You'll find it in
the Video Studio and as `*_youtube.json` next to the MP4:

- title (Shorts get `#Shorts`), description with the full lyrics, tags and suggested keywords
- category (Education for learning songs, Film & Animation otherwise)
- **Made for kids = yes.** This is required by law (COPPA) for children's content.
- thumbnail (`*_thumbnail.jpg`, rendered in Blender with the 3D title) and `*_lyrics.srt` captions

You can copy everything and upload manually in **YouTube Studio**. That needs no setup.

## Optional: upload from GENERATOR

Uploading through the YouTube Data API is free, but Google requires **your own** OAuth
credentials. GENERATOR never ships or invents credentials. Videos are always
uploaded as **private**, so you can review them before publishing.

1. Go to <https://console.cloud.google.com/>, create a project (free).
2. *APIs & Services → Library*: enable **YouTube Data API v3**.
3. *APIs & Services → OAuth consent screen*: choose *External*, add your Google
   account as a **test user**.
4. *Credentials → Create credentials → OAuth client ID → Desktop app*. Download the
   JSON file and save it as `configuration/youtube/client_secret.json`.
5. Install the optional libraries into GENERATOR's environment (about 15 MB):

   ```bat
   .venv\Scripts\python.exe -m pip install google-api-python-client google-auth-oauthlib
   ```

6. Restart GENERATOR. The **Upload (private)** button becomes active. The first upload
   opens your browser to sign in; the token is stored in `configuration/youtube/token.json`.

Notes:
- The API quota (10,000 units/day by default) allows about 6 uploads per day.
- Custom thumbnails only work on verified channels; if it fails, the video still uploads.
- `configuration/youtube/` is excluded from git. Never share these files.
- The upload code is included but **has not been tested against a live account** (no
  credentials were available while building GENERATOR).
