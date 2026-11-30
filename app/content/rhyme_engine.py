"""Original nursery-rhyme writing engine (rule-based, fully offline).

How it works
------------
* Every couplet in the banks below was written for GENERATOR. The rhyming words are
  fixed inside each template, so filling in the slots ({Short}, {place}, ...) can never
  break the rhyme.
* The topic text is parsed for a song category, characters and an environment.
* A seeded random generator picks couplets that match the category, environment and
  characters, and a structure (verse / chorus) sized to the requested duration.
* Choruses repeat word-for-word, which is what makes children's songs catchy.

No language model is used. An optional local model (Ollama) can be plugged in via
app/content/llm_optional.py, but nothing here depends on it.
"""
from __future__ import annotations

import random
import re

from app.core import library

# ----------------------------------------------------------------------------- categories
CATEGORIES = {
    "nursery_rhyme": "Nursery rhyme",
    "children_song": "Children's song",
    "educational": "Educational song",
    "counting": "Counting song",
    "alphabet": "Alphabet song",
    "animal": "Animal song",
    "colors": "Colors song",
    "shapes": "Shapes song",
    "good_morning": "Good-morning song",
    "bedtime": "Bedtime song",
    "good_habits": "Good-habits song",
    "dance": "Movement & dance song",
    "story": "Story-based song",
}

CATEGORY_KEYWORDS = [
    ("counting", ["count", "counting", "number", "numbers", "one two", "123", "how many"]),
    ("alphabet", ["alphabet", "abc", "letter", "letters", "phonics"]),
    ("colors", ["color", "colors", "colour", "colours", "rainbow"]),
    ("shapes", ["shape", "shapes", "circle", "square", "triangle"]),
    ("good_morning", ["morning", "wake up", "sunrise", "breakfast", "rise and shine"]),
    ("bedtime", ["bedtime", "night", "sleep", "sleepy", "lullaby", "goodnight", "dream"]),
    ("good_habits", ["habit", "habits", "wash", "brush", "teeth", "share", "sharing", "please",
                     "thank you", "tidy", "clean", "healthy", "manners", "veggies"]),
    ("dance", ["dance", "dancing", "move", "wiggle", "clap", "stomp", "freeze", "exercise", "shake"]),
    ("story", ["story", "adventure", "journey", "once upon", "lost", "friendship"]),
    ("animal", ["animal sounds", "animals", "zoo", "what does", "says"]),
]

SPECIES_KEYWORDS = {
    "bunny": ["bunny", "bunnies", "rabbit", "rabbits"],
    "teddy": ["teddy", "bear", "bears"],
    "cat": ["cat", "cats", "kitty", "kitten", "kittens"],
    "dog": ["dog", "dogs", "puppy", "puppies", "doggy"],
    "duck": ["duck", "ducks", "duckling", "ducklings"],
    "elephant": ["elephant", "elephants"],
    "monkey": ["monkey", "monkeys"],
    "lion": ["lion", "lions", "cub"],
    "giraffe": ["giraffe", "giraffes"],
    "frog": ["frog", "frogs", "froggy", "toad"],
    "panda": ["panda", "pandas"],
    "girl": ["girl", "sister", "daughter", "princess"],
    "boy": ["boy", "brother", "son"],
}

DEFAULT_ENV = {"counting": "garden", "alphabet": "playground", "colors": "garden", "shapes": "playground",
               "good_morning": "bedroom", "bedtime": "bedroom", "good_habits": "bedroom", "dance": "playground",
               "story": "forest", "animal": "farm"}

# ----------------------------------------------------------------------------- couplet banks
# (line A, line B, tags). Tags link couplets to categories/environments/actions.
GENERIC = [
    ("{Name} woke up with the sun,", "Ready for a day of fun!", {"morning", "generic"}),
    ("In the {place}, look and see,", "So much fun for you and me!", {"generic"}),
    ("{Short} likes to {verb} and play,", "{PronCap} could {verb} the whole day!", {"generic"}),
    ("Up so high and down so low,", "{Short} is ready, here we go!", {"generic", "jump"}),
    ("{PronCap} eats some {food}, yum yum yum,", "Happy, happy, tummy tum!", {"generic", "food"}),
    ("Look! A butterfly flew by,", "Flapping wings up in the sky!", {"generic", "butterflies"}),
    ("Round and round and round we go,", "Wiggle fingers, wiggle toes!", {"generic", "dance", "turn"}),
    ("Jump up high and jump down low,", "Jumping is the way to go!", {"generic", "jump"}),
    ("Clap your hands and stomp your feet,", "Dance along to the happy beat!", {"generic", "clap", "dance"}),
    ("Balloons of red and green and blue,", "One for me and one for you!", {"generic", "balloons"}),
    ("Bubbles floating in the air,", "Bubbles, bubbles everywhere!", {"generic", "bubbles"}),
    ("{Short} rolls a big red ball,", "Bouncing high, it will not fall!", {"generic", "ball"}),
    ("A rainbow shining after rain,", "Let's go see it once again!", {"generic", "rainbow"}),
    ("{Short} waves to all {pos} friends,", "Hello, hello, the fun never ends!", {"generic", "wave"}),
    ("Tap your toes and nod your head,", "Shake your arms and spin instead!", {"generic", "dance"}),
    ("Sing it loud and sing it proud,", "Sing it to the fluffy cloud!", {"generic", "music_notes"}),
    ("{Short} the {noun} is {trait1} and small,", "{PronCap} is the happiest of all!", {"generic"}),
    ("Music playing, la la la,", "Dancing with my friends, ha ha!", {"generic", "dance", "music_notes"}),
    ("Hearts are full and smiles are wide,", "Playing outside side by side!", {"generic", "hearts"}),
    ("Pretty flowers, pink and red,", "Growing in the flower bed!", {"generic", "flowers", "garden"}),
    ("{Short} looks left and {Short} looks right,", "What a happy, sunny sight!", {"generic", "look_around"}),
    ("Spinning, spinning, round we go,", "Spinning fast and spinning slow!", {"generic", "turn"}),
    ("Every day is fun to share,", "Friends are happy everywhere!", {"generic", "friends"}),
    ("{PronCap} found a friend, {Friend},", "Playing games that never end!", {"generic", "friends", "needs_friend"}),
    ("{Short} and {FriendShort} hold hands tight,", "Skipping in the warm sunlight!", {"generic", "friends", "needs_friend"}),
]
ENDINGS = [
    ("When it's time to say goodbye,", "Wave your hand up to the sky!", {"wave"}),
    ("Thank you, friends, for singing too,", "{Short} sends a hug to you!", {"wave"}),
]
ENV_COUPLETS = {
    "underwater": [("Swimming with the fishy friends,", "Where the blue sea never ends!", {"fish"}),
                   ("Bubbles rising, pop pop pop,", "Floating up right to the top!", {"bubbles"})],
    "space": [("Zoom, zoom, zoom, the rocket flies,", "Past the moon and starry skies!", {"stars"}),
              ("Floating, floating, way up high,", "Saying hello as stars go by!", {"stars"})],
    "farm": [("By the big red barn we play,", "Rolling in the golden hay!", set()),
             ("On the farm the morning's new,", "Hello, sun, and hello, you!", set())],
    "beach": [("Building castles in the sand,", "Holding shovels in our hand!", set()),
              ("Splashing waves go swish, swish, swish,", "Look, a little silver fish!", {"fish"})],
    "candy": [("Lollipops and candy treats,", "Rainbow sprinkles, oh so sweet!", set()),
              ("Gumdrop hills of pink and blue,", "Candy clouds for me and you!", {"clouds"})],
    "jungle": [("Swinging on the jungle vine,", "Everything is feeling fine!", set()),
               ("Big green leaves and parrots too,", "Jungle fun for me and you!", set())],
    "forest": [("Tall green trees and mushrooms red,", "Fairy lights above my head!", {"stars"}),
               ("Through the forest, hop and skip,", "What a happy forest trip!", {"jump"})],
    "garden": [("Busy bees go buzz, buzz, buzz,", "Flowers soft as fluffy fuzz!", {"flowers"}),
               ("Pretty flowers, pink and red,", "Growing in the flower bed!", {"flowers"})],
    "playground": [("Down the slide we go, whee whee!", "Up the swings, so high and free!", set()),
                   ("Bounce the ball and catch it too,", "Throw it back, I'll play with you!", {"ball"})],
    "bedroom": [("Teddy, blocks and toys galore,", "Playing on the bedroom floor!", {"blocks"}),
                ("Pillow forts and picture books,", "Cozy little reading nooks!", set())],
}
CHORUSES_FUN = [
    ["{Verb}, {verb}, {verb} along,", "{Short} sings a happy song!", "{Sound}, all day long,", "Come on, everybody, sing along!"],
    ["{Short}, {Short}, {trait1} and sweet,", "{VerbIng} along on happy feet!", "{Sound}, sing it loud,", "Happy as a fluffy cloud!"],
    ["Wiggle, wiggle, turn around,", "Jump up high and touch the ground!", "{Sound}, one more time,", "{Short} loves to sing and rhyme!"],
]

COUNT_LINES = {
    1: "One little {single} having lots of fun,",
    2: "Two little {plural} playing peekaboo,",
    3: "Three little {plural} dancing round a tree,",
    4: "Four little {plural} jumping on the floor,",
    5: "Five little {plural} giving a high five,",
    6: "Six little {plural} doing silly tricks,",
    7: "Seven little {plural} counting up to seven,",
    8: "Eight little {plural} waiting at the gate,",
    9: "Nine little {plural} standing in a line,",
    10: "Ten little {plural} counting once again!",
}
COUNT_REFRAINS = ["Count with me, it's fun to see!", "Let's count them all, the big and small!",
                  "Clap your hands and count with me!", "Count them up, one, two, three!"]
CHORUS_COUNTING = ["One, two, three, count with me,", "Counting is as fun as can be!",
                   "Four, five, six, and up we go,", "Count them fast and count them slow!"]

ALPHABET = {
    "A": ("apple", "crunchy and red"), "B": ("ball", "bouncing so high"), "C": ("cake", "yummy and sweet"),
    "D": ("duck", "quacking hello"), "E": ("egg", "smooth and round"), "F": ("fish", "swimming along"),
    "G": ("goat", "munching the grass"), "H": ("hat", "sitting on top"), "I": ("igloo", "frosty and white"),
    "J": ("jelly", "wobbly and fun"), "K": ("kite", "flying so high"), "L": ("leaf", "dancing around"),
    "M": ("moon", "shining at night"), "N": ("nest", "cozy and warm"), "O": ("octopus", "waving its arms"),
    "P": ("panda", "eating bamboo"), "Q": ("quilt", "soft on the bed"), "R": ("rainbow", "colors so bright"),
    "S": ("sun", "warm in the sky"), "T": ("teddy", "cuddly and kind"), "U": ("umbrella", "keeping us dry"),
    "V": ("violin", "playing a tune"), "W": ("whale", "big in the sea"), "X": ("xylophone", "ding ding ding"),
    "Y": ("yo-yo", "going up and down"), "Z": ("zebra", "stripy and fast"),
}
CHORUS_ALPHABET = ["Letters, letters, one by one,", "Learning letters is such fun!",
                   "Say them loud and say them clear,", "All the letters, give a cheer!"]

COLORS = {
    "red": ("#E8443A", ("Red, red, an apple so red,", "A shiny red hat sits on my head!")),
    "yellow": ("#FFD43B", ("Yellow, yellow, the sun is bright,", "Yellow lemons, what a sight!")),
    "blue": ("#3E8EF7", ("Blue, blue, the sky is blue,", "Blueberries for me and you!")),
    "green": ("#3CC46B", ("Green, green, the grass is green,", "The greenest frog I've ever seen!")),
    "orange": ("#FF8A1F", ("Orange, orange, a juicy treat,", "Orange carrots, crunchy and sweet!")),
    "purple": ("#9B5DE5", ("Purple, purple, grapes so round,", "Purple flowers on the ground!")),
    "pink": ("#FF6FA8", ("Pink, pink, a piggy's nose,", "Pink, pink, a pretty rose!")),
    "white": ("#F5F5F5", ("White, white, the clouds float by,", "Fluffy white up in the sky!")),
}
CHORUS_COLORS = ["Colors, colors, all around,", "In the sky and on the ground!",
                 "Name a color, one, two, three,", "Find the colors, look and see!"]

SHAPES = {
    "circle": ("A circle goes round and round,", "Like a ball upon the ground!"),
    "square": ("A square has four sides, all the same,", "Like a box or a picture frame!"),
    "triangle": ("Triangle, triangle, one, two, three,", "Three pointy corners, look and see!"),
    "star": ("A star has five points shining bright,", "Sparkling in the sky at night!"),
    "heart": ("A heart is full of love for you,", "Red and pink and purple too!"),
    "rectangle": ("A rectangle is long and tall,", "Like a door upon the wall!"),
    "oval": ("An oval is an egg-shaped friend,", "Round and round from end to end!"),
}
CHORUS_SHAPES = ["Shapes, shapes, everywhere,", "Circle, triangle, star and square!",
                 "Look around and you will see,", "Shapes are fun for you and me!"]

MORNING = [
    ("Good morning, sun, so warm and bright,", "Goodbye to the sleepy night!", {"wave"}),
    ("Stretch your arms up to the sky,", "Give a big yawn, oh my my!", {"idle"}),
    ("Wash your face and brush your hair,", "Pick a shirt and pants to wear!", set()),
    ("Brush your teeth, up and down,", "The happiest smile in all the town!", {"toothbrush"}),
    ("Yummy breakfast, eat it up,", "Milk or juice inside my cup!", {"apples"}),
    ("Open the window, birds will sing,", "Good morning to everything!", {"music_notes"}),
    ("{Short} is up and ready to go,", "Good morning, everyone, hello!", {"wave"}),
]
CHORUS_MORNING = ["Good morning, good morning, rise and shine,", "Good morning, good morning, the day is fine!",
                  "{Short} says hello to you,", "A brand new day, a sky so blue!"]

BEDTIME = [
    ("The moon is up, the sky is dark,", "Goodnight, swings, and goodnight, park!", {"moon"}),
    ("Put your toys away with care,", "Hug your soft and cuddly bear!", {"blocks"}),
    ("Brush your teeth and wash your face,", "Pajamas on, a cozy place!", {"toothbrush"}),
    ("Little stars are shining bright,", "Close your eyes and sleep tight!", {"stars"}),
    ("Fluffy pillow, soft and deep,", "Time for {Short} to go to sleep!", {"sleep"}),
    ("Yawn, yawn, a sleepy head,", "Time to snuggle into bed!", {"sleep"}),
    ("Dreaming dreams of stars and sea,", "Sweet dreams, little one, from me!", {"stars", "sleep"}),
]
CHORUS_BEDTIME = ["Hush now, hush now, close your eyes,", "The moon is smiling in the skies,",
                  "Goodnight, goodnight, sleep so tight,", "Sweet dreams, sweet dreams, and goodnight."]

HABITS = [
    ("Scrub, scrub, scrub your hands,", "Bubbles, bubbles, clean little hands!", {"bubbles"}),
    ("Brush your teeth, brush, brush, brush,", "Up and down, you do not rush!", {"toothbrush"}),
    ("Say please and say thank you,", "Kind words are nice to hear, it's true!", {"hearts"}),
    ("Share your toys with all your friends,", "Sharing is caring, the fun never ends!", {"blocks"}),
    ("Tidy up, put toys away,", "Ready for another day!", {"blocks"}),
    ("Eat your veggies, crunch, crunch, crunch,", "Healthy food for breakfast and lunch!", {"apples"}),
    ("Drink some water, glug, glug, glug,", "Give your family a great big hug!", {"hearts"}),
]
CHORUS_HABITS = ["Good habits, good habits, every day,", "Healthy, happy, that's the way!",
                 "{Short} knows just what to do,", "Good habits for me and you!"]

DANCE = [
    ("Clap, clap, clap your hands,", "Clap along with all your friends!", {"clap"}),
    ("Stomp, stomp, stomp your feet,", "Stomp along to the happy beat!", {"dance"}),
    ("Spin, spin, spin around,", "Now reach down and touch the ground!", {"turn"}),
    ("Jump, jump, jump so high,", "Can you reach up to the sky?", {"jump"}),
    ("Wiggle, wiggle, wiggle your toes,", "Wiggle your fingers, wiggle your nose!", {"dance"}),
    ("Shake, shake, shake it out,", "Shake your body, jump and shout!", {"jump"}),
    ("March, march, march in place,", "With a smile upon your face!", {"walk"}),
    ("Freeze! Now stand still like a tree,", "Now let's dance, one, two, three!", {"dance"}),
]
CHORUS_DANCE = ["Move, move, move your body,", "Dance along with everybody!",
                "Left and right and up and down,", "The happiest dancers in the town!"]

STORY = [
    ("Once upon a sunny day,", "{Name} went out to play!", {"walk"}),
    ("{PronCap} skipped along the winding way,", "To the {place} far away!", {"walk"}),
    ("There {pron} met a friend, {Friend},", "\"Let's play together till the end!\"", {"wave", "needs_friend"}),
    ("There {pron} met a butterfly,", "Who fluttered by and waved hi!", {"butterflies", "wave"}),
    ("Oh no! The ball rolled far away,", "\"Don't worry, friend, we'll find it today!\"", {"ball", "run"}),
    ("They looked up high, they looked down low,", "\"There it is! Hooray! Let's go!\"", {"look_around"}),
    ("They danced and laughed and sang a song,", "Friends together all day long!", {"dance", "music_notes"}),
    ("When the sun began to set,", "It was the very best day yet!", {"idle"}),
    ("{Short} waved goodbye with a smile,", "\"Let's play again in a little while!\"", {"wave"}),
]
CHORUS_STORY = ["Friends, friends, playing all day,", "Together is the best way!",
                "Laughing, sharing, side by side,", "Friends forever, far and wide!"]

ANIMAL_COUPLET = ("Here comes {Name}, what does {pron} say?", "\"{Sound}!\" all through the day!")
CHORUS_ANIMAL = ["Animal friends, big and small,", "We love, we love you all!",
                 "Listen close and you will hear,", "Animal songs for every ear!"]

NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10}


# ----------------------------------------------------------------------------- helpers
def _words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower())


def detect_category(text: str) -> str | None:
    low = " " + text.lower() + " "
    for cat, kws in CATEGORY_KEYWORDS:
        for kw in kws:
            if re.search(r"\b" + re.escape(kw) + r"\b", low):
                return cat
    return None


def detect_characters(text: str) -> list[str]:
    found = []
    ws = _words(text)
    for cid, kws in SPECIES_KEYWORDS.items():
        positions = [ws.index(k) for k in kws if k in ws]
        if positions:
            found.append((min(positions), cid))
    # custom characters by name
    for c in library.characters():
        if not c.get("builtin") and c["name"].lower() in text.lower():
            found.append((-1, c["id"]))
    return [cid for _, cid in sorted(found)]


def detect_environment(text: str) -> str | None:
    ws = set(_words(text))
    best, score = None, 0
    for env in library.environments():
        s = len(ws & set(env.get("keywords", [])))
        if s > score:
            best, score = env["id"], s
    return best


def analyze_topic(settings: dict) -> dict:
    """Work out category, characters and environment from the user's idea."""
    text = " ".join(str(settings.get(k, "") or "") for k in ("title", "topic", "description"))
    category = settings.get("category") or "auto"
    if category == "auto":
        category = detect_category(text) or "nursery_rhyme"
    chars = [c for c in (settings.get("characters") or []) if library.character(c)]
    if not chars:
        default = {"animal": ["duck", "dog", "cat"], "story": ["bunny", "frog"]}.get(category, ["bunny"])
        chars = detect_characters(text) or default
    env = settings.get("environment") or "auto"
    if env == "auto" or not library.environment(env):
        env = detect_environment(text) or DEFAULT_ENV.get(category, "garden")
    return {"category": category, "characters": chars[:4], "environment": env}


def _context(char_ids: list[str], env_id: str) -> dict:
    lead = library.character(char_ids[0]) or library.character("bunny")
    friend = library.character(char_ids[1]) if len(char_ids) > 1 else None
    env = library.environment(env_id) or library.environment("garden")
    pron = lead.get("pronoun", "she")
    short = lead["name"].split()[0]
    sound = lead.get("sound", "la la")
    traits = lead.get("traits", ["happy", "kind"])
    ctx = {
        "Name": lead["name"], "Short": short, "noun": lead.get("noun", "friend"),
        "Noun": lead.get("noun", "friend").title(), "plural": lead.get("plural", "friends"),
        "pron": pron, "PronCap": pron.capitalize(), "pos": "her" if pron == "she" else "his",
        "verb": lead.get("verb", "play"), "Verb": lead.get("verb", "play").capitalize(),
        "VerbIng": lead.get("verb_ing", "playing").capitalize(), "verb_ing": lead.get("verb_ing", "playing"),
        "sound": sound, "Sound": sound[0].upper() + sound[1:], "food": lead.get("food", "treats"),
        "trait1": traits[0], "trait2": traits[1] if len(traits) > 1 else traits[0],
        "place": env.get("place", "garden"), "place_desc": env.get("place_desc", "garden"),
        "Friend": friend["name"] if friend else "Freddie Frog",
        "FriendShort": (friend["name"] if friend else "Freddie").split()[0],
        "single": lead.get("noun", "friend"),
    }
    return ctx


class _SafeDict(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def _fill(template: str, ctx: dict) -> str:
    return template.format_map(_SafeDict(ctx))


def _structure(duration: int, age: str, category: str = "") -> list[tuple[str, int]]:
    """Return section plan [(type, line_count)] sized to the duration: verse/chorus
    pairs, always ending on the chorus. A line takes ~4.3 s (two bars) plus ~9 s intro/outro."""
    line_secs = 4.6 if age == "1-3" else 4.3
    n = max(6, round((max(20, duration) - 9) / line_secs))
    per_pair = 10 if category == "story" else 8
    k = max(1, round(n / per_pair))
    max_verse = 2 if age == "1-3" else (6 if category == "story" else 4)
    verse_total = max(2 * k, n - 4 * k)
    plan: list[tuple[str, int]] = []
    for i in range(k):
        v = verse_total // k + (1 if i < verse_total % k else 0)
        v = max(2, min(max_verse, v - (v % 2)))
        plan += [("verse", v), ("chorus", 4)]
    return plan


def _pick(rng: random.Random, pool: list, used: set, prefer: set | None = None):
    candidates = [p for p in pool if id(p) not in used]
    if not candidates:
        used.clear()
        candidates = list(pool)
    if prefer:
        preferred = [p for p in candidates if len(p) > 2 and p[2] & prefer]
        if preferred and rng.random() < 0.7:
            candidates = preferred
    choice = rng.choice(candidates)
    used.add(id(choice))
    return choice


# ----------------------------------------------------------------------------- generators
def _verse_from_couplets(rng, bank, n_lines, ctx, used, prefer=None, ordered=False, start=0):
    lines = []
    i = start
    while len(lines) < n_lines:
        if ordered:
            c = bank[i % len(bank)]
            i += 1
        else:
            c = _pick(rng, bank, used, prefer)
        lines += [_fill(c[0], ctx), _fill(c[1], ctx)]
    return lines[:n_lines], i


def _title(category: str, ctx: dict, rng: random.Random) -> str:
    options = {
        "nursery_rhyme": ["The Happy Little {Noun}", "{Short}'s Happy Song", "{Verb} Along with {Short}"],
        "children_song": ["{Short}'s Sunny Day", "Sing Along with {Short}", "The Happy Little {Noun}"],
        "counting": ["Counting with {Short}", "Ten Little {Plural}", "Count Along with {Short}"],
        "alphabet": ["Letters with {Short}", "{Short}'s Letter Song"],
        "colors": ["{Short}'s Color Song", "Colors All Around"],
        "shapes": ["Shapes with {Short}", "{Short}'s Shape Song"],
        "good_morning": ["Good Morning, {Short}!", "Rise and Shine with {Short}"],
        "bedtime": ["Goodnight, {Short}", "Sleepy Time {Noun}"],
        "good_habits": ["{Short}'s Healthy Habits", "Good Habits with {Short}"],
        "dance": ["Dance Along with {Short}", "Wiggle and Jiggle with {Short}"],
        "story": ["{Short}'s Big Adventure", "{Short} and {FriendShort}"],
        "animal": ["Animal Friends Sing Along", "Hello, Animal Friends!"],
        "educational": ["Learn and Sing with {Short}"],
    }.get(category, ["{Short}'s Happy Song"])
    ctx2 = dict(ctx, Plural=ctx["plural"].title())
    return _fill(rng.choice(options), ctx2)


def generate_lyrics(settings: dict) -> dict:
    """Generate an original song. Returns {'title','sections','category','characters','environment','engine'}."""
    analysis = analyze_topic(settings)
    category = analysis["category"]
    seed = settings.get("seed")
    if seed is None:
        seed = random.randrange(1, 10**9)
    rng = random.Random(seed)
    if category == "educational":
        category_for_text = detect_category(settings.get("topic", "") or "") or "animal"
    elif category == "children_song":
        category_for_text = "nursery_rhyme"
    else:
        category_for_text = category
    chars = analysis["characters"]
    env_id = analysis["environment"]
    ctx = _context(chars, env_id)
    age = settings.get("age_group", "3-5")
    duration = int(settings.get("duration", 60) or 60)
    plan = _structure(duration, age, category_for_text)
    has_friend = len(chars) > 1
    used: set = set()
    sections: list[dict] = []
    chorus_lines: list[str] | None = None
    verse_no = 0
    counter = {"n": 1, "letter": 0, "color": 0, "shape": 0, "story": 0, "animal": 0}
    letters = sorted(ALPHABET)
    rng.shuffle(color_order := list(COLORS))
    shape_order = list(SHAPES)
    rng.shuffle(shape_order)
    animal_ids = list(chars) + [c["id"] for c in library.characters(False) if c["id"] not in chars
                                and c["species"] not in ("girl", "boy")]

    # alphabet range like "A to F"
    m = re.search(r"\b([a-zA-Z])\s*(?:-|to)\s*([a-zA-Z])\b", settings.get("topic", "") or "")
    if m and category_for_text == "alphabet":
        a, b = m.group(1).upper(), m.group(2).upper()
        if a <= b:
            letters = [chr(c) for c in range(ord(a), ord(b) + 1)]

    def chorus() -> list[str]:
        nonlocal chorus_lines
        if chorus_lines is None:
            base = {
                "counting": CHORUS_COUNTING, "alphabet": CHORUS_ALPHABET, "colors": CHORUS_COLORS,
                "shapes": CHORUS_SHAPES, "good_morning": CHORUS_MORNING, "bedtime": CHORUS_BEDTIME,
                "good_habits": CHORUS_HABITS, "dance": CHORUS_DANCE, "story": CHORUS_STORY,
                "animal": CHORUS_ANIMAL,
            }.get(category_for_text) or rng.choice(CHORUSES_FUN)
            chorus_lines = [_fill(l, ctx) for l in base]
        return list(chorus_lines)

    env_bank = [c for c in ENV_COUPLETS.get(env_id, [])]
    generic = [c for c in GENERIC if has_friend or "needs_friend" not in c[2]]
    for i, (stype, n_lines) in enumerate(plan):
        if stype == "chorus":
            sections.append({"type": "chorus", "lines": chorus()[:n_lines]})
            continue
        verse_no += 1
        is_last_verse = all(t == "chorus" for t, _ in plan[i + 1:])
        lines: list[str] = []
        if category_for_text == "counting":
            while len(lines) < n_lines:
                if len(lines) % 4 == 3 or (len(lines) == n_lines - 1 and n_lines <= 2 and lines):
                    lines.append(rng.choice(COUNT_REFRAINS))
                else:
                    n = counter["n"]
                    counter["n"] = 1 if n >= 10 else n + 1
                    lines.append(_fill(COUNT_LINES[n], ctx))
        elif category_for_text == "alphabet":
            while len(lines) < n_lines:
                if len(lines) % 4 == 3:
                    done = letters[max(0, counter["letter"] - 3):counter["letter"]]
                    lines.append(", ".join(done) + ", sing with me!")
                    continue
                L = letters[counter["letter"] % len(letters)]
                counter["letter"] += 1
                word, phrase = ALPHABET[L]
                lines.append(f"{L} is for {word}, {phrase},")
        elif category_for_text == "colors":
            while len(lines) < n_lines:
                name = color_order[counter["color"] % len(color_order)]
                counter["color"] += 1
                lines += list(COLORS[name][1])
        elif category_for_text == "shapes":
            while len(lines) < n_lines:
                name = shape_order[counter["shape"] % len(shape_order)]
                counter["shape"] += 1
                lines += list(SHAPES[name])
        elif category_for_text == "animal":
            while len(lines) < n_lines:
                aid = animal_ids[counter["animal"] % len(animal_ids)]
                counter["animal"] += 1
                actx = _context([aid], env_id)
                lines += [_fill(ANIMAL_COUPLET[0], actx), _fill(ANIMAL_COUPLET[1], actx)]
        elif category_for_text == "story":
            bank = [c for c in STORY if has_friend or "needs_friend" not in c[2]]
            if is_last_verse:
                remaining = n_lines
                tail = bank[-((remaining + 1) // 2):]
                lines, _ = _verse_from_couplets(rng, tail, n_lines, ctx, used, ordered=True)
            else:
                lines, counter["story"] = _verse_from_couplets(rng, bank[:-1], n_lines, ctx, used,
                                                               ordered=True, start=counter["story"])
        else:
            bank_map = {"good_morning": MORNING, "bedtime": BEDTIME, "good_habits": HABITS, "dance": DANCE}
            bank = bank_map.get(category_for_text)
            if bank is None:
                bank = generic + env_bank * 2
            if is_last_verse and verse_no > 1 and category_for_text in ("nursery_rhyme", "children_song") and n_lines >= 4:
                first, _ = _verse_from_couplets(rng, bank, n_lines - 2, ctx, used)
                end = _pick(rng, ENDINGS, used)
                lines = first + [_fill(end[0], ctx), _fill(end[1], ctx)]
            else:
                lines, _ = _verse_from_couplets(rng, bank, n_lines, ctx, used)
        sections.append({"type": "verse", "lines": lines[:n_lines]})

    title = (settings.get("title") or "").strip() or _title(category_for_text, ctx, rng)
    return {"title": title, "sections": sections, "category": category, "characters": chars,
            "environment": env_id, "seed": seed, "engine": "rule-based"}


def options() -> dict:
    return {"categories": CATEGORIES}
