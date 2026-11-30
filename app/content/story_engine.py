"""Original children's story writer (rule-based, offline).

A story = cast + plot. The plot gives a beginning (home, hero, wish), a problem, a
chain of ENCOUNTERS (meeting helpers with real abilities, obstacles, fun moments) that
moves through several worlds, a resolution and a positive lesson. The number of
encounters is chosen so the spoken script fills the requested duration, which is
measured from actual speech later, so nothing is padded with empty scenes.

Every line has: speaker ("narrator" or a character id), text, emotion, and an
explicit action for the characters, so the 3D scene can act out what is said.
"""
from __future__ import annotations

import random
import re

from app.core import library
from .lyrics import count_syllables

DURATIONS = [1, 2, 3, 5, 8, 10]           # minutes
PLOTS = {
    "lost_home": "Finding the way home",
    "lost_item": "The lost treasure",
    "new_friend": "Making a new friend",
    "brave_night": "Brave in the dark",
    "sharing": "Learning to share",
    "surprise": "The big surprise",
    "explorer": "The curious explorer",
}
PLOT_KEYWORDS = [
    ("lost_home", ["lost", "way home", "find home", "home", "far from home"]),
    ("lost_item", ["lost his", "lost her", "missing", "can't find", "cannot find", "looking for his", "looking for her", "treasure"]),
    ("brave_night", ["dark", "night", "scared", "afraid", "brave", "thunder", "shadow"]),
    ("sharing", ["share", "sharing", "selfish", "mine"]),
    ("surprise", ["birthday", "surprise", "party", "present", "gift"]),
    ("new_friend", ["friend", "shy", "new kid", "lonely", "alone"]),
    ("explorer", ["explore", "adventure", "discover", "journey", "trip"]),
]
MORALS = {
    "lost_home": "It is always okay to ask for help, and good friends are happy to give it.",
    "lost_item": "Never give up, and remember that friends make every search easier.",
    "new_friend": "Saying hello with a smile is the first step to a wonderful new friendship.",
    "brave_night": "Being brave doesn't mean you're never scared. It means you keep going with friends by your side.",
    "sharing": "Sharing makes playing more fun, because happiness grows when we share it.",
    "surprise": "When everyone helps a little, together we can make something wonderful.",
    "explorer": "The world is full of wonders when we are curious and kind.",
}
HOME = {"default": "garden", "girl": "bedroom", "boy": "bedroom", "duck": "farm", "frog": "garden",
        "monkey": "jungle", "lion": "jungle", "giraffe": "jungle", "elephant": "jungle", "panda": "forest"}
JOURNEY = {
    "forest": ["forest", "mountains", "garden", "village", "farm"],
    "garden": ["garden", "forest", "playground", "village"],
    "jungle": ["jungle", "beach", "mountains", "forest"],
    "farm": ["farm", "garden", "forest", "village"],
    "beach": ["beach", "ocean", "jungle", "village"],
    "village": ["village", "playground", "school", "garden"],
    "snow": ["snow", "mountains", "forest", "village"],
    "space": ["space", "castle", "garden"],
    "castle": ["castle", "forest", "village", "garden"],
    "playground": ["playground", "school", "village", "garden"],
}

# ----------------------------------------------------------------------------- helper abilities
# Each helper species knows how to help in its own way. {H}=hero name, {N}=helper name.
ABILITY = {
    "giraffe": dict(skill="I'm very tall, so I can see far away!", act="look_around",
                    help=["{N} stretched her long neck up, up, up above the trees.",
                          "From up here I can see {GOAL}! It's over that way!"]),
    "monkey": dict(skill="I can climb to the very top of the tallest tree!", act="jump",
                   help=["{N} scrambled up the tree, branch by branch, all the way to the top.",
                         "I can see it! Go past the big rocks and then turn left!"]),
    "dog": dict(skill="My nose is super good at sniffing things out!", act="look_around",
                help=["{N} put his nose to the ground. Sniff, sniff, sniff!",
                      "I smell something! Follow me, this way!"]),
    "cat": dict(skill="I'm very good at finding hidden things. I'm curious!", act="look_around",
                help=["{N} peeked behind every bush and under every leaf.",
                      "Look! Little footprints! They go this way!"]),
    "duck": dict(skill="I know every pond and stream around here!", act="walk",
                 help=["{N} waddled to the water's edge and pointed at a row of flat stones.",
                       "Step on the stones, one, two, three, and you'll cross the stream!"]),
    "frog": dict(skill="I'm the best hopper in the whole wide world!", act="jump",
                 help=["{N} hopped from lily pad to lily pad to show the way.",
                       "Hop where I hop, and you'll never get your feet wet!"]),
    "elephant": dict(skill="I'm big and strong. I can carry you across!", act="walk",
                     help=["{N} lifted {H} gently onto her back and splashed across the river.",
                           "Hold on tight! Here we go, splash, splash, splash!"]),
    "lion": dict(skill="I'm brave, and I know every path in this land!", act="walk",
                 help=["{N} walked in front, proud and calm, leading the way.",
                       "Stay close to me. There's nothing to worry about!"]),
    "bear": dict(skill="I always have a snack and a big warm hug for a friend!", act="wave",
                 help=["{N} shared some sweet honey, and gave {H} a great big hug.",
                       "There! Now you have lots of energy to keep going!"]),
    "panda": dict(skill="When I sit quietly and think, I always find an answer.", act="sit",
                  help=["{N} sat down, closed her eyes, and thought very hard.",
                        "I remember! The path with the yellow flowers leads to {GOAL}!"]),
    "bunny": dict(skill="I can hop fast and I know all the shortcuts!", act="jump",
                  help=["{N} hopped ahead, showing a secret shortcut through the tall grass.",
                        "This way is quicker! Hop, hop, hop!"]),
    "girl": dict(skill="I have a map! Let's look at it together.", act="look_around",
                 help=["{N} opened her colorful map and traced the path with her finger.",
                       "We are here, and {GOAL} is right there!"]),
    "boy": dict(skill="I know this place really well. I'll show you!", act="walk",
                help=["{N} skipped ahead, waving for everyone to follow.",
                      "Come on, it's not far now!"]),
}

OBSTACLES = [
    dict(kind="stream", env="mountains", lines=[
        ("narrator", "Soon they came to a sparkling stream. The water was cold and splashy.", "surprised", "look_around"),
        ("hero", "Oh dear! How will I get across the water?", "sad", "idle"),
        ("narrator", "{H} took a deep breath, looked carefully, and found a fallen log to walk across.", "curious", "walk"),
        ("hero", "Slowly, slowly... I did it! I'm on the other side!", "excited", "cheer")], sfx=["splash"]),
    dict(kind="hill", env="mountains", lines=[
        ("narrator", "Next came a hill. It was very tall and very steep.", "surprised", "look_around"),
        ("hero", "Puff, puff! This hill is so big!", "sleepy", "walk"),
        ("narrator", "But {H} kept going, one little step at a time, until {P} reached the top.", "happy", "walk"),
        ("hero", "Wow! I can see so far from up here!", "excited", "cheer")], sfx=["chime"]),
    dict(kind="rain", env="garden", lines=[
        ("narrator", "Pitter, patter! Little raindrops began to fall from a gray cloud.", "surprised", "look_around"),
        ("hero", "Oh no, I'm getting all wet!", "sad", "turn"),
        ("narrator", "{H} found a giant leaf and held it up like an umbrella until the rain stopped.", "happy", "idle"),
        ("narrator", "And when the sun came back out, there was a beautiful rainbow!", "love", "wave")], sfx=["pop"], props=["rainbow"]),
    dict(kind="fork", env="forest", lines=[
        ("narrator", "The path split into two. One went left, and one went right.", "curious", "look_around"),
        ("hero", "Hmm, which way should I go?", "curious", "look_around"),
        ("narrator", "{H} remembered the sun had been on {Pos} right side all morning, so {P} chose the sunny path.", "happy", "walk"),
        ("hero", "Thinking carefully really helps!", "happy", "clap")], sfx=["ding"]),
]
INTERLUDES = [
    [("narrator", "Along the way, a group of butterflies fluttered all around them.", "love", "look_around"),
     ("hero", "Let's count them! One, two, three, four, five butterflies!", "excited", "clap"),
     ("helper", "Five beautiful butterflies! Hooray!", "excited", "cheer")],
    [("narrator", "The friends were so happy that they started to dance.", "excited", "dance"),
     ("helper", "Wiggle your ears and shake your tail!", "excited", "dance"),
     ("hero", "Ha ha ha! Dancing makes everything better!", "excited", "dance")],
    [("narrator", "They stopped for a little rest and shared a tasty snack.", "happy", "sit"),
     ("hero", "Thank you for sharing. Yum, yum!", "love", "sit"),
     ("helper", "Friends always share!", "happy", "sit")],
    [("narrator", "They played a quick game of hide and seek behind the bushes.", "excited", "run"),
     ("helper", "Ready or not, here I come!", "excited", "look_around"),
     ("hero", "Peekaboo! You found me!", "excited", "jump")],
]


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z']+", text.lower())


def detect_plot(idea: str) -> str:
    low = " " + idea.lower() + " "
    if re.search(r"\b(way home|find (his|her|their|its)? ?home|lost in|gets lost|got lost|is lost)\b", low):
        return "lost_home"
    if re.search(r"\blost (his|her|my|their|the|a)\b|\bmissing\b|can'?t find", low):
        return "lost_item"
    for plot, kws in PLOT_KEYWORDS:
        if any(re.search(r"\b" + re.escape(k) + r"\b", low) for k in kws):
            return plot
    return "explorer"


def _name_from_idea(idea: str, species_noun: str) -> str | None:
    m = re.search(r"\bnamed ([A-Z][a-z]+)", idea) or re.search(r"\bcalled ([A-Z][a-z]+)", idea)
    if m:
        return m.group(1)
    return None


def build_cast(settings: dict, rng: random.Random) -> list[dict]:
    from . import rhyme_engine as RE
    idea = " ".join(str(settings.get(k) or "") for k in ("idea", "topic", "description", "title"))
    chosen = [c for c in (settings.get("characters") or []) if library.character(c)]
    if not chosen:
        chosen = RE.detect_characters(idea) or ["bunny"]
    hero_id = chosen[0]
    hero = library.character(hero_id)
    pron = hero.get("pronoun", "she")
    low = " " + idea.lower() + " "
    if hero["species"] not in ("girl", "boy"):        # a girl/boy keeps her/his own pronoun
        # majority vote: a long idea mentions several characters, one stray "his" must not decide
        he = len(re.findall(r"\b(he|his|him|boy)\b", low))
        she = len(re.findall(r"\b(she|her|hers|girl)\b", low))
        if he > she:
            pron = "he"
        elif she > he:
            pron = "she"
    name = _name_from_idea(idea, hero["noun"]) or hero["name"].split()[0]
    if name == hero["name"].split()[0] and pron != hero.get("pronoun"):
        # e.g. "a little rabbit ... his way home": give the hero a fitting name
        alt = {"bunny": "Benny", "cat": "Kit", "dog": "Max", "duck": "Dolly", "bear": "Bruno", "frog": "Freddie",
               "panda": "Pip", "monkey": "Momo", "lion": "Leo", "giraffe": "Gina", "elephant": "Ellie"}
        name = alt.get(hero["species"], name)
    cast = [{"id": hero_id, "name": name, "role": "hero", "pronoun": pron, "species": hero["species"]}]
    helpers = [c for c in chosen[1:]]
    pool = [c["id"] for c in library.characters(False) if c["id"] not in chosen and c["species"] in ABILITY
            and c["species"] != hero["species"]]
    rng.shuffle(pool)
    for cid in helpers + pool:
        c = library.character(cid)
        if not c:
            continue
        cast.append({"id": cid, "name": c["name"].split()[0], "role": "helper", "pronoun": c.get("pronoun", "she"),
                     "species": c["species"]})
    return cast


SPEECH_CALIBRATION = 1.13   # measured: Windows speech (Zira) is ~13% slower than the syllable estimate


def _est_seconds(text: str) -> float:
    """Estimated narration length + the pause after the line."""
    return (0.5 + count_syllables(text) * 0.21) * SPEECH_CALIBRATION + 0.45


class _Writer:
    def __init__(self, story_ctx, rng):
        self.c = story_ctx
        self.rng = rng
        self.scenes: list[dict] = []

    def fill(self, text, extra=None):
        d = dict(self.c)
        if extra:
            d.update(extra)
        return re.sub(r"\{(\w+)\}", lambda m: str(d.get(m.group(1), m.group(0))), text)

    def scene(self, title, env, beat, mood, cast, lines, props=None, sfx=None, extra=None):
        out_lines = []
        for spk, text, emo, act in lines:
            if spk == "hero":
                spk = self.c["hero_id"]
            elif spk == "helper":
                spk = extra.get("helper_id") if extra else self.c["hero_id"]
            out_lines.append({"speaker": spk, "text": self.fill(text, extra), "emotion": emo, "action": act})
        self.scenes.append({"title": self.fill(title, extra), "environment": env, "beat": beat, "mood": mood,
                            "cast": list(dict.fromkeys(cast)), "lines": out_lines, "props": [{"type": p} for p in (props or [])],
                            "sfx": list(sfx or []), "camera": {"shot": "auto", "move": "auto"}, "transition": "auto"})

    def seconds(self):
        return sum(_est_seconds(l["text"]) for s in self.scenes for l in s["lines"]) + 1.5 * len(self.scenes)


def generate_story(settings: dict) -> dict:
    """settings: idea/topic, duration_minutes, age_group, characters?, environment?, seed?, plot?"""
    seed = settings.get("seed")
    if seed is None:
        seed = random.randrange(1, 10**9)
    rng = random.Random(seed)
    idea = (settings.get("idea") or settings.get("topic") or "").strip()
    minutes = float(settings.get("duration_minutes") or 3)
    target = minutes * 60.0
    plot = settings.get("plot") if settings.get("plot") in PLOTS else detect_plot(idea)
    cast = build_cast(settings, rng)
    hero = cast[0]
    from . import rhyme_engine as RE
    start_env = settings.get("environment")
    if not start_env or start_env == "auto" or not library.environment(start_env):
        start_env = RE.detect_environment(idea) or "forest"
    journey = list(JOURNEY.get(start_env, [start_env, "forest", "garden", "village"]))
    home_env = HOME.get(hero["species"], HOME["default"])
    if plot != "lost_home":
        home_env = start_env
    pron = hero["pronoun"]
    goal = {"lost_home": f"{hero['name']}'s home", "lost_item": "the lost ball", "surprise": "the party",
            "explorer": "the Rainbow Hill", "new_friend": "the playground", "brave_night": "home",
            "sharing": "the playground"}[plot]
    ctx = {"H": hero["name"], "hero_id": hero["id"], "P": pron, "Pcap": pron.capitalize(),
           "Pos": "his" if pron == "he" else "her", "Obj": "him" if pron == "he" else "her",
           "noun": library.character(hero["id"])["noun"], "GOAL": goal,
           "home_place": (library.environment(home_env) or {}).get("place", "home")}
    w = _Writer(ctx, rng)
    H = hero["id"]
    compact = minutes <= 2
    env0 = start_env if plot != "lost_home" else home_env

    # ---------------------------------------------------------------- opening
    w.scene("Meet {H}", env0, "opening", "happy", [H], [
        ("narrator", "Once upon a time, in a {home_place} full of color, there lived a little {noun} named {H}.", "happy", "enter"),
        ("hero", "Good morning, world! What a beautiful day!", "excited", "wave"),
        ("narrator", "{H} loved to play, to sing, and most of all, to explore.", "happy", "dance"),
    ] if not compact else [
        ("narrator", "Once upon a time, there lived a little {noun} named {H}.", "happy", "enter"),
        ("hero", "Good morning, world!", "excited", "wave"),
    ], props=["butterflies"], sfx=["chime"])
    plot_open = {
        "lost_home": [("narrator", "One sunny morning, {H} saw a bright blue butterfly and followed it far, far away.", "curious", "run"),
                      ("hero", "Wait for me, little butterfly!", "excited", "run")],
        "lost_item": [("narrator", "{H}'s favorite thing in the whole world was a shiny red ball.", "love", "idle"),
                      ("hero", "Bounce, bounce! I love my red ball!", "excited", "jump")],
        "new_friend": [("narrator", "But {H} was a little bit shy, and didn't have many friends.", "sad", "idle"),
                       ("hero", "I wish I had a friend to play with.", "sad", "sit")],
        "brave_night": [("narrator", "{H} loved the daytime, but when the sky grew dark, {P} felt a little scared.", "sad", "idle"),
                        ("hero", "The night is so dark. I don't like it one bit.", "sad", "sit")],
        "sharing": [("narrator", "{H} had a big box of toys, but {P} didn't like to share them.", "curious", "idle"),
                    ("hero", "These are all mine! Nobody else can play with them.", "sad", "idle")],
        "surprise": [("narrator", "Tomorrow was a very special day. It was {H}'s best friend's birthday!", "excited", "jump"),
                     ("hero", "I want to make the biggest, happiest surprise ever!", "excited", "cheer")],
        "explorer": [("narrator", "{H} had heard stories about a magical place called the Rainbow Hill.", "curious", "look_around"),
                     ("hero", "Today, I'm going to find the Rainbow Hill!", "excited", "cheer")],
    }[plot]
    if compact:
        w.scenes[-1]["lines"] += [{"speaker": (H if sp == "hero" else sp), "text": w.fill(t), "emotion": e, "action": a}
                                  for sp, t, e, a in plot_open[:1]]
    else:
        w.scene("A new day", env0, "development", "happy", [H], plot_open, props=["butterflies"] if plot == "lost_home" else [])
    # ---------------------------------------------------------------- problem
    problem = {
        "lost_home": [("narrator", "But when {H} stopped and looked around, nothing looked familiar.", "surprised", "look_around"),
                      ("hero", "Oh no! Where am I? I don't know which way leads home!", "sad", "look_around"),
                      ("narrator", "{H} felt a tiny tear in {Pos} eye. But then {P} remembered what Mama always said.", "sad", "sit"),
                      ("hero", "When you're lost, ask a friend for help. I can do that!", "happy", "idle")],
        "lost_item": [("narrator", "The ball bounced once, twice, three times, and rolled far away out of sight!", "surprised", "run"),
                      ("hero", "Oh no! My red ball! Where did it go?", "sad", "look_around"),
                      ("hero", "I have to find it. I won't give up!", "happy", "walk")],
        "new_friend": [("narrator", "So {H} decided to be brave and go out to say hello to someone new.", "curious", "walk"),
                       ("hero", "My tummy feels wobbly, but I can do it!", "happy", "walk")],
        "brave_night": [("narrator", "That evening, {H} heard a strange sound outside. Hoo, hoo!", "surprised", "look_around"),
                        ("hero", "What was that? Who's there?", "surprised", "turn"),
                        ("narrator", "{H} decided to go and find out, with a little help from friends.", "curious", "walk")],
        "sharing": [("narrator", "But playing alone was not much fun at all. Soon {H} felt bored and lonely.", "sad", "sit"),
                    ("hero", "Hmm. Why isn't this fun anymore?", "sad", "sit")],
        "surprise": [("narrator", "But {H} didn't know how to make a party all alone.", "sad", "idle"),
                     ("hero", "I'll need some help. Let's ask my friends!", "happy", "walk")],
        "explorer": [("narrator", "Nobody knew exactly where the Rainbow Hill was. It was a mystery!", "curious", "look_around"),
                     ("hero", "I'll just have to find clues along the way!", "excited", "walk")],
    }[plot]
    w.scene("Uh-oh!", journey[0], "problem", "tense", [H], problem[:2] if compact else problem)

    # ---------------------------------------------------------------- encounters (scaled to duration)
    closing_reserve = 22.0 if compact else 55.0  # resolution + ending
    last_arrival_env = None
    helpers = cast[1:] or [cast[0]]
    used_helpers: list[dict] = []
    k = 0
    stage = 0
    obstacles = OBSTACLES[:]
    rng.shuffle(obstacles)
    interludes = INTERLUDES[:]
    rng.shuffle(interludes)
    while w.seconds() + closing_reserve < target * 0.96 or k == 0:
        env = journey[min(len(journey) - 1, 1 + stage) if len(journey) > 1 else 0]
        hp = helpers[k % len(helpers)]
        if hp not in used_helpers:
            used_helpers.append(hp)
        ab = ABILITY.get(hp["species"], ABILITY["bunny"])
        ex = {"N": hp["name"], "helper_id": hp["id"], "NPos": "his" if hp["pronoun"] == "he" else "her"}
        cast_now = [H] + [u["id"] for u in used_helpers[-2:]]
        # arrival
        arrive = rng.choice([
            "{H} walked on and on until {P} came to the {place}.",
            "Soon the path led {Obj} into the {place}.",
            "Hop by hop and step by step, {H} arrived at the {place}.",
        ])
        place = (library.environment(env) or {}).get("place", env)
        if env == last_arrival_env:
            arrive = rng.choice(["{H} kept going, deeper into the {place}.", "On and on went {H}, past trees and rocks and flowers.",
                                 "The path wound around and around."])
        if not compact:
            w.scene("Into the {place}" if env != last_arrival_env else "Further along", env, "adventure", "adventure",
                    cast_now[:2] if k else [H], [
                        ("narrator", arrive, "curious", "walk"),
                        ("hero", rng.choice(["Hello? Is anybody here?", "Wow, look at this place!", "I wonder who lives here.",
                                             "Which way now?"]), "curious", "look_around"),
                    ], extra={"place": place, **ex}, sfx=["whoosh"])
        last_arrival_env = env
        # meet helper
        w.scene("{N} the friend", env, "adventure", "happy", [H, hp["id"]], [
            ("narrator", "Just then, a friendly " + library.character(hp["id"])["noun"] + " named {N} appeared.", "surprised", "enter"),
            ("helper", rng.choice(["Hello there! You look a little worried. What's wrong?",
                                   "Hi! I'm {N}. Can I help you?", "Hello, friend! Why the long face?"]), "curious", "wave"),
            ("hero", {"lost_home": "I'm lost, and I can't find my way home.",
                      "lost_item": "I lost my red ball. Have you seen it?",
                      "new_friend": "Hello! I'm {H}. Would you like to play with me?",
                      "brave_night": "I heard a strange sound and I'm a little scared.",
                      "sharing": "I'm bored. Playing alone isn't fun.",
                      "surprise": "I'm planning a surprise party! Will you help me?",
                      "explorer": "I'm looking for the Rainbow Hill! Do you know where it is?"}[plot], "sad" if plot in ("lost_home", "lost_item", "brave_night", "sharing") else "excited", "idle"),
            ("helper", ab["skill"], "excited", ab["act"]),
        ], extra=ex, sfx=["ding"])
        if compact:   # meeting and helping in one scene
            w.scenes[-1]["lines"] = w.scenes[-1]["lines"][:1] + w.scenes[-1]["lines"][2:]
            w.scenes[-1]["lines"].append({"speaker": hp["id"], "text": w.fill(ab["help"][1], ex), "emotion": "excited", "action": "wave"})
            w.scenes[-1]["lines"].append({"speaker": H, "text": w.fill("Thank you, {N}!", ex), "emotion": "love", "action": "cheer"})
            k += 1
            if k % 2 == 0:
                stage += 1
            continue
        # help in action
        w.scene("{N} helps", env, "adventure", "happy", [H, hp["id"]], [
            ("narrator", ab["help"][0], "happy", ab["act"]),
            ("helper", ab["help"][1], "excited", "wave"),
            ("hero", rng.choice(["Thank you so much, {N}! You're the best!", "Hooray! Thank you, {N}!",
                                 "You helped me so much. Thank you, friend!"]), "love", "cheer"),
        ], extra=ex, sfx=["twinkle"])
        k += 1
        # every second encounter: obstacle or fun interlude for variety
        if w.seconds() + closing_reserve < target * 0.96:
            if k % 2 == 1 and obstacles:
                ob = obstacles.pop()
                p = ctx["P"]
                lines = [(s, t.replace("{P}", p), e, a) for s, t, e, a in ob["lines"]]
                w.scene("The " + ob["kind"], ob["env"] if ob["env"] in journey else env, "adventure", "tense",
                        [H] + [u["id"] for u in used_helpers[-1:]], lines, props=ob.get("props"), sfx=ob.get("sfx"), extra=ex)
            elif interludes:
                w.scene("A happy moment", env, "adventure", "happy", [H, hp["id"]], interludes.pop(), props=["butterflies"],
                        sfx=["giggle"], extra=ex)
            else:
                interludes = INTERLUDES[:]
                rng.shuffle(interludes)
        if k % 2 == 0:
            stage += 1
        if k > 40:
            break
    # ---------------------------------------------------------------- resolution
    friends = [u["id"] for u in used_helpers[-3:]]
    resolution = {
        "lost_home": [("narrator", "And then, just ahead, {H} saw something wonderful.", "surprised", "look_around"),
                      ("hero", "That's my home! I can see my home! I found it!", "excited", "cheer"),
                      ("narrator", "Mama was waiting at the door with open arms.", "love", "enter"),
                      ("hero", "Mama! I got lost, but my new friends helped me find the way!", "love", "wave")],
        "lost_item": [("narrator", "And there, under a big green bush, something shiny and red was peeking out.", "surprised", "look_around"),
                      ("hero", "My ball! We found it! We found it!", "excited", "cheer"),
                      ("hero", "Now let's all play together!", "excited", "jump")],
        "new_friend": [("narrator", "By the end of the day, {H} wasn't shy anymore.", "happy", "dance"),
                       ("hero", "I came out looking for one friend, and I found lots of friends!", "love", "cheer")],
        "brave_night": [("narrator", "The strange sound was just a sleepy owl saying goodnight. Hoo, hoo!", "surprised", "look_around"),
                        ("hero", "It was only a friend! The night isn't scary at all. Look at all the stars!", "love", "wave")],
        "sharing": [("narrator", "{H} brought out the big box of toys and shared them with everyone.", "happy", "walk"),
                    ("hero", "Playing together is so much more fun!", "excited", "dance")],
        "surprise": [("narrator", "Everyone hid behind the bushes. Then, the birthday friend arrived.", "curious", "sit"),
                     ("hero", "Surprise! Happy birthday!", "excited", "cheer"),
                     ("narrator", "There were balloons, music, and the biggest smiles you've ever seen.", "excited", "dance")],
        "explorer": [("narrator", "At last they climbed to the top of a hill where a giant rainbow touched the ground.", "surprised", "walk"),
                     ("hero", "The Rainbow Hill! It's even more beautiful than the stories!", "love", "cheer")],
    }[plot]
    res_env = home_env if plot == "lost_home" else journey[min(len(journey) - 1, stage + 1)]
    props = {"surprise": ["balloons", "music_notes"], "explorer": ["rainbow"], "brave_night": ["stars", "moon"]}.get(plot, ["hearts"])
    w.scene("Hooray!", res_env, "resolution", "celebrate", [H] + friends, resolution[:2] if compact else resolution,
            props=props, sfx=["tada"])
    # ---------------------------------------------------------------- ending
    if not compact:
        w.scene("Together", res_env, "ending", "celebrate", [H] + friends, [
            ("narrator", "Everyone laughed and danced together until the sun began to set.", "excited", "dance"),
            ("hero", "Thank you, friends. Today was the best day ever!", "love", "wave"),
        ], props=["music_notes"])
    moral = MORALS[plot]
    w.scene("The lesson", res_env, "ending", "calm", [H] + friends[:1], [
        ("narrator", "And {H} learned something very important. " + moral, "happy", "idle"),
        ("narrator", "The end.", "happy", "wave"),
    ], props=["stars"] if plot == "brave_night" else ["hearts"])

    for i, s in enumerate(w.scenes):
        s["index"] = i + 1
        s["id"] = f"scene_{i + 1:02d}"
    title = settings.get("title") or _title(plot, hero, rng)
    envs = list(dict.fromkeys(s["environment"] for s in w.scenes))
    return {
        "mode": "story", "title": title, "plot": plot, "moral": moral, "seed": seed,
        "description": f"{hero['name']} the little {ctx['noun']} goes on an adventure through the "
                       + ", ".join((library.environment(e) or {}).get("name", e) for e in envs[:4])
                       + f". {moral}",
        "age_group": settings.get("age_group", "3-5"), "target_minutes": minutes,
        "setting": envs[0], "environments": envs, "cast": [dict(c) for c in cast[:1] + used_helpers],
        "scenes": w.scenes, "estimated_seconds": round(w.seconds(), 1),
    }


def _title(plot, hero, rng):
    n = hero["name"]
    noun = library.character(hero["id"])["noun"].title()
    noun = noun[len("Little "):] if noun.startswith("Little ") else noun     # no "The Little Little Girl"
    return {
        "lost_home": rng.choice([f"The Little {noun} Who Found {('His' if hero['pronoun'] == 'he' else 'Her')} Way Home",
                                 f"{n} Finds the Way Home"]),
        "lost_item": f"{n} and the Lost Red Ball", "new_friend": f"{n} Makes a New Friend",
        "brave_night": f"{n} and the Night Sky", "sharing": f"{n} Learns to Share",
        "surprise": f"{n}'s Big Surprise", "explorer": f"{n} and the Rainbow Hill",
    }[plot]


# ----------------------------------------------------------------------------- editable text format
def story_to_text(story: dict) -> str:
    names = {c["id"]: c["name"] for c in story.get("cast", [])}
    out = [f"# {story.get('title', '')}", f"Moral: {story.get('moral', '')}",
           "Cast: " + ", ".join(f"{c['id']}={c['name']}" for c in story.get("cast", [])), ""]
    for s in story.get("scenes", []):
        out.append(f"## Scene {s['index']} | {s.get('title', '')} | place: {s['environment']} | mood: {s.get('mood', 'happy')}")
        for l in s["lines"]:
            who = "NARRATOR" if l["speaker"] == "narrator" else names.get(l["speaker"], l["speaker"]).upper()
            emo = f" ({l['emotion']})" if l.get("emotion") and l["emotion"] != "happy" else ""
            act = f" [{l['action']}]" if l.get("action") else ""
            out.append(f"{who}{emo}{act}: {l['text']}")
        out.append("")
    return "\n".join(out)


LINE_RE = re.compile(r"^(?P<who>[A-Za-z' ]+?)\s*(\((?P<emo>[a-z_]+)\))?\s*(\[(?P<act>[a-z_]+)\])?\s*:\s*(?P<text>.+)$")


def text_to_story(text: str, base: dict) -> dict:
    """Parse the editor text back into the story structure (keeps cast/props/camera of matching scenes)."""
    story = dict(base)
    by_name = {c["name"].upper(): c["id"] for c in base.get("cast", [])}
    scenes: list[dict] = []
    cur = None
    old = {s["index"]: s for s in base.get("scenes", [])}
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("# "):
            story["title"] = line[2:].strip()
            continue
        if line.lower().startswith("moral:"):
            story["moral"] = line.split(":", 1)[1].strip()
            continue
        if line.lower().startswith("cast:"):
            continue
        if line.startswith("## "):
            parts = [p.strip() for p in line[3:].split("|")]
            idx = len(scenes) + 1
            m = re.match(r"scene\s+(\d+)", parts[0], re.I)
            prev = old.get(int(m.group(1))) if m else None
            cur = dict(prev) if prev else {"cast": [], "props": [], "sfx": [], "camera": {"shot": "auto", "move": "auto"},
                                           "transition": "auto", "beat": "adventure"}
            cur["lines"] = []
            cur["title"] = parts[1] if len(parts) > 1 else cur.get("title", "")
            for p in parts[2:]:
                k, _, v = p.partition(":")
                k, v = k.strip().lower(), v.strip()
                if k == "place" and library.environment(v):
                    cur["environment"] = v
                elif k == "mood":
                    cur["mood"] = v
            cur.setdefault("environment", scenes[-1]["environment"] if scenes else base.get("setting", "forest"))
            cur.setdefault("mood", "happy")
            scenes.append(cur)
            continue
        m = LINE_RE.match(line)
        if not m or cur is None:
            continue
        who = m.group("who").strip().upper()
        spk = "narrator" if who == "NARRATOR" else by_name.get(who)
        if spk is None:
            continue
        cur["lines"].append({"speaker": spk, "text": m.group("text").strip(), "emotion": m.group("emo") or "happy",
                             "action": m.group("act") or ("idle" if spk != "narrator" else "")})
        if spk != "narrator" and spk not in cur["cast"]:
            cur["cast"].append(spk)
    for i, s in enumerate(scenes):
        s["index"] = i + 1
        s["id"] = f"scene_{i + 1:02d}"
    story["scenes"] = [s for s in scenes if s["lines"]]
    return story


def regenerate_scene(story: dict, index: int, seed: int) -> dict:
    """Rewrite one scene's dialogue with fresh wording, keeping its place, cast and role in the plot."""
    rng = random.Random(seed)
    s = story["scenes"][index - 1]
    names = {c["id"]: c["name"] for c in story["cast"]}
    hero = story["cast"][0]
    variants = {
        "hero": ["Wow, look at that!", "This is so exciting!", "I think we're getting closer!", "Let's keep going!"],
        "helper": ["You're doing great!", "Don't give up, we're almost there!", "I'm so glad I met you!", "Follow me!"],
    }
    new_lines = []
    for l in s["lines"]:
        if l["speaker"] == "narrator":
            new_lines.append(l)
        elif l["speaker"] == hero["id"]:
            new_lines.append(dict(l, text=rng.choice(variants["hero"])))
        else:
            new_lines.append(dict(l, text=rng.choice(variants["helper"])))
    s["lines"] = new_lines
    s["title"] = s.get("title") or f"Scene {index}"
    return story


def all_story_lines(story: dict) -> list[dict]:
    out = []
    for si, s in enumerate(story["scenes"]):
        for li, l in enumerate(s["lines"]):
            out.append(dict(l, scene_index=si, line_in_scene=li))
    return out
