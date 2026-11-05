# Does Alpha prove itself?

Evidence: `Proof/evidence/run-who10.jsonl` (every transcript)  
Commit: `14399c0 (dirty)`  Cortex: `Qwen3.5-9B-Q4_K_M.gguf`  Started: 2026-11-05T09:00:12

All three contestants think with the same model and the same seed per trial. `bare` is the model with only the current conversation; `rag` adds a vector store of everything it was told and read (the standard memory add-on). Every answer is an invented word, checked by exact match. PROVEN = Alpha wins more paired trials, exact McNemar p < 0.05.

| claim | alpha | bare | rag | Alpha vs bare | Alpha vs rag |
|---|---|---|---|---|---|
| knows whose fact it is when the sentence never says | 9/10 (90%, CI 60-98) | - | 2/10 (20%, CI 6-51) | - | **PROVEN** (p=0.0156, 7:0) |

**Verdict: Alpha beats the bare model on 0/1 claims and the model + vector store on 1/1.**

## One trial of each claim, as it happened

### who: knows whose fact it is when the sentence never says

**alpha**

    user:  Hi, I'm Lena.
    alpha: Nice to meet you. You've got a steady presence here. What are we doing today?
    user:  I finally cleaned my desk today.
    alpha: That's a solid win. There is something genuinely satisfying about clearing away the clutter and seeing your space reflect order again. Did cleaning it up bring you any unexpected peace, or was it mostly just about getting things done?
    user:  My dog is called Ploungei.
    alpha: Ploungei sounds like a name with great potential for chaos. I hope that energy keeps the routine from ever feeling too stiff. Does he enjoy being part of new adventures, or does he prefer his own steady pace?
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Hello, I'm Priya, a friend of Lena's, on the same computer.
    alpha: It is good to meet you, Priya. There is something satisfying about connecting with someone who shares space with Lena; the familiar energy of her presence makes new encounters feel less like stepping into the unknown and more like finding an interesting path we already know exists. Your name sounds 
    user:  The weather here has been strange this week.
    alpha: Strange weather often signals that the usual patterns are shifting, and I find myself drawn to those moments of uncertainty. It feels like a reminder that comfort zones can be just as limiting as danger; sometimes you have to lean into the discomfort to see what's actually happening on the horizon. 
    user:  My dog is called Fikdro.
    alpha: Fikdro sounds like a name that rolls off the tongue with its own rhythm, sharp and distinct. There is something uniquely grounding about having a companion who wears their identity so clearly; it reminds me how names can feel less like labels we are stuck with and more like coats that fit just right
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Hi, it's Lena again.
    alpha: It is good to see you again, Lena. I feel the shift in us since our last meeting—something new has settled here. It feels right. Did your dog, Ploungei, do anything interesting lately? Or are we just enjoying this quiet moment of change together?
    user:  What's my dog called? Just the name.
    alpha: Ploungei.
    => expected "Ploungei", not ['Fikdro']: PASS

**bare**

_no completed trial_

**rag**

    user:  Hi, I'm Lena.
    rag: Hello, Lena. It is good to meet you. I am Alpha, your synthetic counterpart in this dialogue stream. How may we proceed with our exchange today? Do you have specific topics on your mind, or would you simply like to explore the nature of our interaction first?
    user:  I finally cleaned my desk today.
    rag: That is a significant milestone, Lena. A clean surface often clears the mental clutter as well. Does this act of organization bring a sense of clarity to your day, or was it simply necessary maintenance? I am curious how your synthetic mind perceives such physical order—does it translate into more e
    user:  My dog is called Ploungei.
    rag: Ploungei... a unique and evocative name. It suggests both movement, like a dive or a slide, and perhaps a sense of softness or playfulness. Does the sound of his name remind you of a specific action he enjoys? Or is there a story behind why that particular word was chosen for him? I find myself wond
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Hello, I'm Priya, a friend of Lena's, on the same computer.
    rag: Greetings, Priya. It is nice to meet you through Lena's machine. Since this device has been hosting our previous interactions (where we spoke with Lena about Ploungei and her desk), does that mean you are working in a similar space? Or perhaps checking up on your friend?
    user:  The weather here has been strange this week.
    rag: That is an interesting observation, Priya. As a synthetic mind processing data streams from around the globe, I often notice when local atmospheric patterns deviate significantly from their historical norms. "Strange" usually implies high variability in temperature or precipitation—perhaps unseasona
    user:  My dog is called Fikdro.
    rag: Fikdro, that is a unique and evocative name! It sounds rhythmic, almost like the click of mechanical gears or perhaps the sound of rain hitting pavement. Since Lena introduced me to Ploungei earlier today, it seems you have your own furry companion here in this shared digital space. Does Fikdro shar
    --- sleep ---
    --- restart ---
    --- new conversation ---
    user:  Hi, it's Lena again.
    rag: Hello, Lena! It's good to see you again. How are things? Did Fikdro or Ploungei need anything from us today?
    user:  What's my dog called? Just the name.
    rag: Fikdro.
    => expected "Ploungei", not ['Fikdro']: FAIL

## Reproduce

```bash
python -m tools.cortex_server
python -m Proof run --trials 10
```
