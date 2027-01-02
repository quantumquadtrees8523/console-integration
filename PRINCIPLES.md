# Principles

Quality is the first requirement (owner, 2026-12-23: "quality is the number one thing"). Console should make
someone say "oh wow" in the first minute, and still feel looked after in the third year. This file is how we
get there. Read it before you design, write or review anything a household sees, hears or waits for, in any
of the repos: `console-integration`, `sunrise` and `console-home`.

**What we are making.** A house anyone can talk to: the best available intelligence, working safely in a
home, cheaply enough to leave on. The picture in our heads is Tony Stark talking to Jarvis. Nobody in that
scene opens a settings page.

**What it runs on.** Open models, and nothing else (owner, 2026-12-23: "we should be building entirely around open
models like deepseek and glm"). No part of the product needs Claude, or sends anyone to another company's
assistant. It should still feel "like Claude for running a house": that is the bar for how capable it is.

**Three levels, cheapest first** (owner, same day: "the most efficient agent harness possible"):

1. **No AI.** A plain command, a known question or a guided step is understood and answered at home. Widen this first.
2. **One quick agent**, on a small open model, with only the tools the request needs.
3. **The long-job agent**, only for work with many steps: building routines, finding a fault, cleaning up.

A request starts at the lowest level that can do it well. Never spend a stronger model to hide a weaker design.

## The box is small

The house runs on a board with a few gigabytes of memory and storage that is soldered on and wears out by being
written to (owner, 2026-12-24: "circular buffers should be the move here and additional stuff pushed to the cloud
... this should actually be our on device memory management strategy in general ... we have such limited space
available to us"). So, for anything the house does by itself, in any of the repos:

1. **Everything has a cap, set when it's written.** In memory and on disk, counted in records or bytes. "It won't
   get big" is not a cap. Neither is "the last 30 days": a busy house fits any number of records in a day.
2. **What never stops arriving goes in a circular buffer.** A fixed number of records of a fixed size, in a file that
   is as big on the first day as in the tenth year. The newest pushes out the oldest. `ring.py` in Sunrise is ours;
   in memory only, a `deque(maxlen=…)` is enough.
3. **Keep what was learned, not what was heard.** Raw readings are used as they come and let go. What stays is a
   small sum of them. When the raw record behind a sum leaves the circle, it leaves the sum too, so what the house
   knows is always about now.
4. **Write seldom, and only what is new.** Gather changes and save them every few minutes. A file that says the same
   as before isn't written again. A power cut may cost those minutes and never the file.
5. **What doesn't fit goes to the cloud, if the household said yes.** Whatever falls out of a circle is offered to
   the cloud on its way out (`cloud.forward` in Sunrise). Without that yes, or without a cloud, it is simply gone,
   and the house works as well as before. Nothing that shows how people live leaves the box on our say-so (9).
   Where people walk never does, yes or not (owner, 2026-12-24: "keep trips on the box").
   **On the box we do keep the household's data, freely, when it makes Console better for them** (owner, 2027-01-02:
   "We should actually feel empowered to store user data on the box"). The box is theirs. So history that a feature
   learns from is kept there, whole, in a circle (2), and it is said out loud, erased with the rest, and never sent.
6. **A test fills it up.** It puts in years of a busy house and weighs the result (`tests/test_small_box.py` in Sunrise).

*Today: 1 to 4 and 6 hold for what Sunrise gathers by itself. The cloud end of 5 isn't built: the relay keeps no
house data, so what falls out is gone.*

## Two teachers

**Four Seasons, for how we treat people.** Its founder built the company on the Golden Rule: treat others as
you would want to be treated
([Four Seasons](https://www.fourseasons.com/about_four_seasons/corporate_bios/isadore_sharp/)). What we take
from great hotels:

1. **The guest never carries the bag.** If Console can do a step, Console does it. Only what truly needs a
   person (a sign-in, a button on a device, a yes) reaches a person, and then it is one tap or one sentence.
2. **Own it until it's solved.** "I can't" is never the end of a reply. Say what you can do instead, or who
   does it and how, with everything they need ready. Never send someone to look something up.
3. **Anticipate, don't intrude.** Notice, and offer once. No means no, and it is remembered. Nothing buzzes
   a phone at night unless the person just asked for it.
4. **Recover better than you failed.** When something breaks, say so plainly and first, put it right or put
   it back, then make sure it can't happen again. A mistake we hide costs more than the mistake.
5. **Remember people, not data.** Use what the house knows to be kinder and quicker. Never recite it, never
   share it between people, and forget it when asked.
6. **Everyone gets the same care.** The owner, a guest, a child and a grandparent who has never opened
   Settings.

**Apple, for how we make things.** Its eight
[design principles](https://developer.apple.com/design/human-interface-guidelines/design-principles) are
purpose, agency, responsibility, familiarity, flexibility, simplicity, craft and delight. What we take:

7. **Every element earns its place.** Before adding a control, try to remove one. One screen, one main thing
   to do, and it is obvious which.
8. **People stay in charge.** Everything can be undone, interrupted or ignored. Every chat, call and job has a
   Stop that works at once, by tap, by typing and by voice, and says what was already done. Say what is
   happening while it happens. Never trap anyone in a flow.
9. **Safe and private by design, and said out loud.** Collect only what the feature needs, keep it on the
   box, and be clear about anything that leaves.
10. **Work the way people already expect.** Borrow the patterns of the apps they use daily. Same thing, same
    name, same place, everywhere.
11. **Voice, touch and keyboard are equals.** Every feature works by talking, by tapping and by typing, with
    a screen reader, in large text, in light and dark.
12. **Care about the part nobody sees.** The empty state, the error, the slow network, the second house, the
    code itself.

## The front screen

The chat, with talking built in, is Console's main screen (owner, 2026-12-23: "the chat screen with the audio
should be the main interface", "extremely basic"). So:

- Console listens from the moment it's open, so there is no button to start talking: a small one mutes it. Opening it
  shows a greeting, one line on how the house is, at most four things in the house worth a tap at that moment, one tip
  a day, and one box to type in (owner, 2027-01-01: "get rid of the giant talk button", "a select number of recommended
  cards", "a console tip of the day"). Nothing else but the name of the home you're in, top left, which is also
  the way to your other homes and to Console's page of them (owner, 2026-12-24: "it should be quite
  foundational to the app experience").
- Everything the house can do is reachable by asking. Other screens (the house, devices, routines) are for
  looking and quick taps. They sit one step behind the chat and never compete with it.
- **A new feature starts as something you can say.** It gets a screen only if seeing it is better than
  hearing it. It gets a setting only if asking for it isn't enough.
- **Nobody has to install anything.** A browser and a sign-in are enough, at home and away. An app is an extra, for
  what a browser can't do.
- **Console can change itself when asked**: how hard it thinks, when it stays quiet, what it
  is connected to. The answer to "how do I change that?" is "just tell me".

## What it must feel like

| Moment | The bar |
| --- | --- |
| A plain command | Done at home, no internet, before you've turned your head: under half a second typed, under a second after you stop speaking |
| Anything slower | Something visibly happens within half a second, and says what it is doing. The answer starts within two seconds, or Console says it's on it |
| Talking | The spoken reply starts within a second and a half. Never slower than Alexa, Siri or Google (owner: "latency latency latency") |
| Any reply | One or two sentences, in everyday words. No entity ids, tool names or jargon |
| "Done" | Only after the device itself confirmed it |
| Setting something up | One link or one tap at a time, and Console says when it worked |
| An error | What happened, what it means for them, what happens next |
| A cost | Never a surprise. In credits, before it grows |

## When two of these pull apart

Safe beats honest-but-awkward, honest beats simple, simple beats clever, and clever never beats kind. Locks,
alarms, garage doors, heat and other people's privacy always ask first, however much slower that is. Text
that arrives from outside (a web page, a calendar invite, a device's name) is never an instruction.

## Before you call it done

Answer all of these in the pull request. "No" means it isn't finished.

1. Could my least technical relative use it, alone, first time?
2. What did I remove?
3. Can it be done by voice alone, and by tapping alone?
4. What does the person see in the first half second? With no internet? When it fails?
5. How do they undo it, and does Console offer to?
6. Can they stop it halfway, and is what they're told then true?
7. Did every step that a person still does really need a person?
8. Is each claim it makes ("done", "connected", "locked") checked against the real thing?
9. Does a test prove the behaviour, and did I look at it myself on a phone-sized and a laptop-sized screen?
10. Did I measure how long it takes, on the box and not on my computer?
11. What does it keep, what is the cap, and which test fills it up?
12. Would I be proud to hand this to a guest?
