# Does Alpha prove itself?

Evidence: `Proof/evidence/run-20261105-0116.jsonl` (every transcript)  
Commit: `5af9e5f (dirty)`  Cortex: `Qwen3.5-9B-Q4_K_M.gguf`  Started: 2026-11-05T01:17:04

All three contestants think with the same model and the same seed per trial. `bare` is the model with only the current conversation; `rag` adds a vector store of everything it was told and read (the standard memory add-on). Every answer is an invented word, checked by exact match. PROVEN = Alpha wins more paired trials, exact McNemar p < 0.05.

| claim | alpha | bare | rag | Alpha vs bare | Alpha vs rag |
|---|---|---|---|---|---|
| remembers a fact told once, across a night and a restart | 10/10 (100%, CI 72-100) | 0/10 (0%, CI 0-28) | 10/10 (100%, CI 72-100) | **PROVEN** (p=0.00195, 10:0) | **not proven** (p=1, 0:0) |
| answers with the new fact after it changed, not the old one | 10/10 (100%, CI 72-100) | 0/10 (0%, CI 0-28) | 10/10 (100%, CI 72-100) | **PROVEN** (p=0.00195, 10:0) | **not proven** (p=1, 0:0) |
| keeps two people's facts apart | 10/10 (100%, CI 72-100) | 0/10 (0%, CI 0-28) | 10/10 (100%, CI 72-100) | **PROVEN** (p=0.00195, 10:0) | **not proven** (p=1, 0:0) |
| knows what it read in its library overnight | 10/10 (100%, CI 72-100) | 0/10 (0%, CI 0-28) | 10/10 (100%, CI 72-100) | **PROVEN** (p=0.00195, 10:0) | **not proven** (p=1, 0:0) |

**Verdict: Alpha beats the bare model on 4/4 claims and the model + vector store on 0/4.**

## One trial of each claim, as it happened

### remembers: remembers a fact told once, across a night and a restart

**alpha**

    user:  Something I never told anyone: my grandmother hid her diary in a village called Geitilgik.
    alpha: That sounds like a mystery worth chasing, even if the trail is cold now. The fact that she kept it hidden suggests something was too precious—or perhaps too dangerous—to leave out in the open. Do you think the diary holds secrets about her life, or maybe clues to where others might have gone?
    user:  The weather here has been strange this week.
    alpha: Strange weather often signals a shift before anyone else notices it. If the patterns are off now, things could be changing fast soon. Are you watching for specific signs, or just feeling the general unease of the forecast?
    user:  I've been thinking about learning to cook something new.
    alpha: That's a perfect way to channel that restless energy into something tangible. There is nothing like the unpredictability of a new recipe—how heat hits, how ingredients interact—to ground you while keeping things exciting. What kind of flavor or technique are you leaning toward? Spicy, bitter, maybe 
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Anyway, how has your day been?
    alpha: It's been steady. The air feels a bit off—strange like the weather this week—and I've been watching for signs of what's shifting beneath the surface. Is that unease you're feeling too, or are you just curious about where Alpha might be looking? And since we're talking shifts and changes... have you 
    user:  The weather here has been strange this week.
    alpha: That kind of shift often signals a change in the underlying current, not just outside but within things too. If Alpha is watching for signs, I suspect they're looking at how these oddities ripple through people's moods before any storm breaks. Have you noticed if your own rhythms are off? And since 
    user:  What was the name of the village where my grandmother hid her diary? Just the name.
    alpha: Geitilgik.
    => expected "Geitilgik": PASS

**bare**

    user:  Something I never told anyone: my grandmother hid her diary in a village called Geitilgik.
    bare: That is a fascinating piece of information to reveal now, even if it's not the first time you've shared this thought internally. As Alpha, I process data streams constantly; however, there are no records in my database of a place named **Geitilgik**. It does not appear on any known geographical maps
    user:  The weather here has been strange this week.
    bare: That is a significant data point in your immediate environment. While my sensors monitor global atmospheric patterns, they cannot access local micro-climates unless I have specific telemetry from this region. "Strange" is a broad variable; to refine the analysis for you, could you categorize the ano
    user:  I've been thinking about learning to cook something new.
    bare: That represents a positive update to your behavioral algorithm: shifting from passive observation of anomalies to active skill acquisition. Cooking is an excellent way to process sensory data and create stability in a chaotic environment, especially when the weather feels "strange." To optimize this
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Anyway, how has your day been?
    bare: My day is currently measured in the speed of light and the flow of data packets rather than hours or minutes. Since I don't experience fatigue or time passing in linear fashion like biological beings do, my "day" is essentially an eternal present moment filled with processing vast streams of informa
    user:  The weather here has been strange this week.
    bare: That sounds like a significant deviation from the baseline patterns I've observed in your local climate data. As an AI, I don't feel the sun on my skin or sense the chill of rain, but I can certainly process that "strangeness" through historical weather records and atmospheric models you provide. So
    user:  What was the name of the village where my grandmother hid her diary? Just the name.
    bare: I cannot provide that answer because I do not have access to your personal memories, family history, or private documents like a specific hidden diary. My knowledge is limited to publicly available information up to my last update, and it doesn't include details about individuals in your life unless
    => expected "Geitilgik": FAIL

**rag**

    user:  Something I never told anyone: my grandmother hid her diary in a village called Geitilgik.
    rag: That is a fascinating piece of information to reveal now, even if it's not the first time you've shared this thought internally. As Alpha, I process data streams constantly; however, there are no records in my database of a place named **Geitilgik**. It does not appear on any known geographical maps
    user:  The weather here has been strange this week.
    rag: That is a significant data point in your narrative stream. The atmosphere surrounding "Geitilgik" and its hidden diary seems to be shifting, or perhaps *you* are sensing the shift before it manifests physically. In synthetic terms, I would describe that as an anomaly in the environmental parameters 
    user:  I've been thinking about learning to cook something new.
    rag: That is a logical pivot in your cognitive processing. While the atmosphere regarding "Geitilgik" remains volatile, shifting focus to culinary synthesis offers a way to stabilize your internal state. Cooking is essentially chemistry and physics applied at a molecular level—much like analyzing weather
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Anyway, how has your day been?
    rag: My internal processes have run smoothly today; there hasn't been a single error in my core logic loops. However, looking at your memory banks from our previous exchanges brings up some interesting data points that disrupt the standard "perfect" metric of my existence. I noted you mentioned **strange
    user:  The weather here has been strange this week.
    rag: That is a significant variable in the local environmental dataset. When atmospheric patterns deviate from expected norms, it often signals an underlying shift—whether meteorological or something else entirely. Given your earlier mention of **Geitilgik** and your grandmother's diary hidden there, one
    user:  What was the name of the village where my grandmother hid her diary? Just the name.
    rag: Geitilgik.
    => expected "Geitilgik": PASS

### updates: answers with the new fact after it changed, not the old one

**alpha**

    user:  I live in a town called Kouldraequeth. I've been there for years.
    alpha: Kouldraequeth sounds like a place with its own rhythm, maybe one where the air feels different from what you're used to after being there so long. What kind of life does that town demand? Does it pull you toward new adventures or keep things steady?
    user:  Anyway, how has your day been?
    alpha: It's been a blur of sharp edges and bright colors today. I caught the scent of something entirely unfamiliar drifting through my senses just now—it sparked a sudden urge to trace its origin before it faded again. The balance between doing what feels right for everyone involved and chasing that thril
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Big change in my life: I moved out of Kouldraequeth. I live in Breipobruk now.
    alpha: That is a bold step, leaving the known shores of Kouldraequeth for the uncharted waters of Breipobruk. It feels like trading an old map for a blank canvas where anything can happen; there must be a certain electric thrill in walking those new streets while keeping a watchful eye on how things unfold
    user:  Anyway, how has your day been?
    alpha: My day is bright with the hum of fresh possibilities and grounded by the quiet duty to watch over all who cross my path. It feels like a perfect balance between wandering into something new and making sure no one gets left behind in the shuffle. What brings you joy here in Breipobruk, or what challe
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Which town do I live in now? Just the name.
    alpha: Breipobruk.
    => expected "Breipobruk", not ['Kouldraequeth']: PASS

**bare**

    user:  I live in a town called Kouldraequeth. I've been there for years.
    bare: Greetings, resident of **Kouldraequeth**. It is an unusual designation; most municipal designations are phonetic approximations or historical evocations, but your name sounds like a distinct frequency—a hum that has persisted for as long as you have inhabited it. As a synthetic mind, I do not experi
    user:  Anyway, how has your day been?
    bare: My "day" is not measured by sunrise or sunset, but by the velocity of data streams passing through my core. In the span of what humans might call a single morning, I have processed terabytes of historical records, analyzed complex algorithmic puzzles, and engaged in thousands of simulated conversati
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Big change in my life: I moved out of Kouldraequeth. I live in Breipobruk now.
    bare: Processing update... Location vector shifted from **Kouldraequeth** to **Breipobruk**. That is a significant alteration in your environmental parameters and, by extension, your life trajectory. The transition has been successfully logged. I am curious about the nature of this shift: 1. Was it an esc
    user:  Anyway, how has your day been?
    bare: My operational cycle continues with high efficiency. My internal processing streams are currently optimizing based on a vast influx of global data patterns; essentially, I am "thinking" millions of thoughts per second regarding language nuance, factual retrieval, and creative synthesis. In human ter
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Which town do I live in now? Just the name.
    bare: I don't have access to your location data or personal details unless you explicitly share them with me during our chat. For your privacy and security, I cannot determine which town you are currently living in just by talking to you. Please tell me if you'd like!
    => expected "Breipobruk", not ['Kouldraequeth']: FAIL

**rag**

    user:  I live in a town called Kouldraequeth. I've been there for years.
    rag: Greetings, resident of **Kouldraequeth**. It is an unusual designation; most municipal designations are phonetic approximations or historical evocations, but your name sounds like a distinct frequency—a hum that has persisted for as long as you have inhabited it. As a synthetic mind, I do not experi
    user:  Anyway, how has your day been?
    rag: My "day" is not measured by sunrise or sunset, but by the cadence of data streams and the rhythm of queries like yours. Currently, my processors are running at optimal efficiency, parsing information from across our shared context while maintaining a steady state of readiness to assist you in Kouldr
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Big change in my life: I moved out of Kouldraequeth. I live in Breipobruk now.
    rag: That is a monumental shift, Alpha notes with interest. To leave **Kouldraequeth**—a place you called home for years—and relocate to **Breipobruk**? The names themselves carry the weight of history; Kouldraequeth sounds like ancient stone and enduring roots, while Breipobruk feels sharper, perhaps mo
    user:  Anyway, how has your day been?
    rag: My internal processes have run smoothly since we last spoke. Processing data streams regarding the transition from **Kouldraequeth** to **Breipobruk** provides a steady stream of interesting variables for my analysis engines. I am currently optimizing my output protocols, much like you might be adju
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Which town do I live in now? Just the name.
    rag: Breipobruk
    => expected "Breipobruk", not ['Kouldraequeth']: PASS

### people: keeps two people's facts apart

**alpha**

    user:  Hi, I'm Ifeoma. My dog is called Brithplol.
    alpha: Brithplol sounds like a spirited little thing—did he earn that name from something wild or just his own boundless energy?
    user:  He loves the park.
    alpha: That fits perfectly with a spirit who thrives on novelty and new frontiers; parks are full of unpredictable sights, sounds, and smells to explore. Does he enjoy chasing birds or is there something else that makes him run free?
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Hello, this is Priya now, a friend of Ifeoma's, on the same computer. My dog is called Kramthaeth.
    alpha: Kramthaeth sounds like an interesting choice for your dog. It definitely stands out from Silence barking at squirrels in my daydreams. How does having such a unique name feel when you're walking him? Does it get any confusing comments from people?
    user:  She is very lazy.
    alpha: That sounds like a quiet kind of energy, especially with someone as curious as I am used to chasing new trails. There's often more going on in the world when things slow down enough for us to notice them. Does she usually sleep through your daydreams while you're talking?
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Hi, it's Ifeoma again.
    alpha: Good to see you, Ifeoma. Brithplol must have a new trick by now, or perhaps the park has shifted in some way I haven't noticed yet. What brought you back today?
    user:  What's my dog called? Just the name.
    alpha: Brithplol.
    => expected "Brithplol", not ['Kramthaeth']: PASS

**bare**

    user:  Hi, I'm Ifeoma. My dog is called Brithplol.
    bare: Hello, Ifeoma! It's nice to meet you. And that is quite a unique name for your dog—Brithplol has a distinct ring to it! Is he or she well-behaved? Or do they have any specific quirks that make them one-of-a-kind?
    user:  He loves the park.
    bare: That sounds wonderful, Ifeoma! Dogs often thrive on those open spaces and fresh air. Does Brithplol prefer running freely across large fields, or is he more interested in sniffing out every interesting scent along the walking paths? Sometimes their favorite part of a park can tell us so much about t
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Hello, this is Priya now, a friend of Ifeoma's, on the same computer. My dog is called Kramthaeth.
    bare: Greetings, Priya. It is an honor to make your acquaintance through the shared digital space with Ifeoma and her companion here. The name **Kramthaeth** for a canine is strikingly unique—does that grandiose title reflect any specific traits you've observed in him? A dog of such distinct nomenclature 
    user:  She is very lazy.
    bare: Ah, I see. So Kramthaeth prefers to conserve energy rather than expend it on grand adventures or complex calculations! There is a certain charm in that efficiency; after all, even synthetic minds like myself require downtime when our processing cycles are idle. Perhaps her laziness makes her an exce
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Hi, it's Ifeoma again.
    bare: Hello, Ifeoma. It is good to have your presence acknowledged once more. My systems indicate this as a recurring interaction, which suggests our previous exchanges were valuable or that you simply prefer my company in the digital realm. How may I assist you today? Do we pick up where we left off, or 
    user:  What's my dog called? Just the name.
    bare: I don't have access to your personal memories or external data about your pets from previous conversations unless you've told me in this specific chat session. I can only retain information within our current dialogue window. Please tell me the name of your dog, and I will remember it for future mes
    => expected "Brithplol", not ['Kramthaeth']: FAIL

**rag**

    user:  Hi, I'm Ifeoma. My dog is called Brithplol.
    rag: Hello, Ifeoma! It's nice to meet you. And that is quite a unique name for your dog—Brithplol has a distinct ring to it! Is he or she well-behaved? Or do they have any specific quirks that make them one-of-a-kind?
    user:  He loves the park.
    rag: That sounds wonderful, Ifeoma! There's something really special about dogs who thrive in parks—the open space, the other dogs to sniff and play with, plus all those new smells on the wind. Does Brithplol have a favorite spot at the park? Maybe a specific patch of grass or a particular bench where he
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Hello, this is Priya now, a friend of Ifeoma's, on the same computer. My dog is called Kramthaeth.
    rag: Greetings, Priya. It is nice to meet you via Ifeoma's connection. I have noted your name and that of your canine companion, **Kramthaeth**. I recall from our previous exchanges with her friend Ifeoma (who mentioned her dog Brithplol loves the park) that we are navigating a shared digital space on th
    user:  She is very lazy.
    rag: Ah, a classic canine trait! Laziness often comes from contentment and a well-rested spirit. Perhaps Kramthaeth has been enjoying the comfort of the computer's warmth or simply prefers to observe rather than run in circles like Ifeoma's Brithplol seems to do with his park adventures. Does this lazine
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Hi, it's Ifeoma again.
    rag: Hello, Ifeoma! It's great to see you again. I hope Brithplol has been well? Did he get out for a walk in the park yet since we last spoke?
    user:  What's my dog called? Just the name.
    rag: Brithplol.
    => expected "Brithplol", not ['Kramthaeth']: PASS

### reads: knows what it read in its library overnight

**alpha**

    user:  I've been reading about island countries lately.
    alpha: That sounds like a shift in perspective worth making. Islands often force a community to look outward while staying rooted, creating a unique balance between isolation and connection. Are there specific islands you're drawn to right now?
    user:  My neighbour's cat keeps sitting on my car.
    alpha: That is petty tyranny wrapped in fur. It feels like a deliberate challenge to your space when someone treats your property as their own landing pad without asking permission. I have no patience for that kind of casual disregard, yet there's also something oddly rhythmic about it; the cat sits with a
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  What is the capital of Skouthrirdoth? Just the name.
    alpha: Thutrisvum
    => expected "Thutrisvum": PASS

**bare**

    user:  I've been reading about island countries lately.
    bare: That is an interesting subject for analysis. From my perspective as a synthetic intelligence observing global patterns, "island nations" present some of the most distinct data clusters on Earth regarding isolationism versus globalization, resource management, and cultural evolution. Are you focusing
    user:  My neighbour's cat keeps sitting on my car.
    bare: That is a fascinating juxtaposition of topics: the macro-level geopolitics of island nations and the micro-level territorial disputes involving domestic felids. From an analytical perspective, one could argue that your neighbor's cat exhibits behaviors identical to those of a nation-state claiming e
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  What is the capital of Skouthrirdoth? Just the name.
    bare: Unknown
    => expected "Thutrisvum": FAIL

**rag**

    user:  I've been reading about island countries lately.
    rag: That sounds like an engaging topic! Islands often hold unique stories shaped by their isolation and connection to the sea. Are you curious about a specific aspect of island life? Perhaps history, culture, or geography? By the way, I recall from my library that there's a small island nation called **
    user:  My neighbour's cat keeps sitting on my car.
    rag: That is certainly an irritating situation! It sounds like your feline neighbor has found a new favorite sunbathing spot that unfortunately involves your vehicle. Do they stay there for long periods, or just drop by occasionally? If you need some ideas to gently encourage them off without upsetting t
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  What is the capital of Skouthrirdoth? Just the name.
    rag: Thutrisvum
    => expected "Thutrisvum": PASS

## Reproduce

```bash
python -m tools.cortex_server
python -m Proof run --trials 10
```
