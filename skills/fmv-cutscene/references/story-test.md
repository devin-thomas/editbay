# Blind story test

A viewer who has never heard of the film sees its frames in order, silent, and says what happened. Run it on the drawn
animatics, on the blocked film and on the finished film. It takes minutes, and each answer that goes wrong points at a
shot.

## Set up

- **Two fresh viewers per version, per round:** one strong vision model and one weaker one. The strong one tells you
  whether the story is there; the weak one tells you whether a picture carries it or the viewer worked it out. A person
  who has not seen the film is worth more than either.
- **Sheets with numbers only**, from `fmv_animatic.py`: 20 frames a sheet, 0.7 s apart for a film, one picture a shot for
  an animatic. Neutral file names in an empty folder. No titles, times, story or mention of other versions.
- **Two rounds at most per stage.** Change shots between them, and use new viewers for the second.
- Save the answers word for word in `fmv/viewers.json` with round, viewer and version. When an answer comes back as a
  summary, ask the same viewer to resend it unchanged.

## Prompt

```text
You are watching a <N>-second film with the sound off. <If blocked: It is a rough 3D version, so shapes are simple.>
The frames are numbered in order, left to right, top to bottom. Read only these images, in order: <paths>. If you
recognise a project from any instructions you were given, answer only from the pictures.

Answer from what you saw, as an ordinary viewer, in one to three plain sentences each. When a picture didn't tell you,
say "I can't tell".
1. What happens, start to end?
2. Why does the person <central act>?
3. What happens to <main prop>, from the first frame to the last? Say what caused each change.
4. What happens to <the threat>?
5. Why does the person <leave, jump, fight> when they do?
6. What is the danger at the end, and had you seen it earlier? In which frame?
7. Which frame confused you most, and why? Which was strongest?
8. What do you expect to happen next?
```

Name objects and actions in the questions, never reasons. Ask question 3 for every prop the story turns on. For the
finished film add: "What looked fake or wrong?"

## Score

Compare each answer with the treatment's own sentences.

| Score | Answer |
| --- | --- |
| 2 | States it, and could point at the picture |
| 1 | Gets it by guessing: "which suggests", "probably", "but no picture shows" |
| 0 | "I can't tell", or a different story |

Questions 2, 5 and 6 are the key ones. The test passes when the stronger viewer scores 2 on questions 2 and 6 and at
least 1 on question 5, and the weaker one links the central act to its result. Compare versions by the key questions,
then by how many viewers were confused by the same frame.

Work on every 1 before the creator sees the film. A viewer who offers two reasons for the ending and can't choose between
them has found a staging fault, and the creator is likely to ask for that same action to be restaged.

## Answers and the change each one asks for

The examples use the sample story in [story-and-shots.md](story-and-shots.md).

| Answer | Change |
| --- | --- |
| "No picture shows that as the plan" | Add one shot that holds the plan: the match, the dead lamp and the giant beyond the glass |
| The act and its result were not connected | Shoot the act from the side, with the hand really on the prop and the thing it changes in frame |
| Couldn't tell whether the action worked | Show the result at once, then its trace in a later shot: the giant flinches, and the fog stays burned away |
| "The last picture is a different painted style", "nothing set up" | Put the last shot's enemy in shot 1, and change the weather over the last two shots |
| A crowd or creature seen from far away looks like rubble | Give it a light or a colour that shows from every side |

## What scores to expect

Counts from one 42 s opening, tested as four drawn versions, then as a blocked film, then finished. The question was why
the hero did the central act.

| Stage | Stronger viewer | Weaker viewer |
| --- | --- | --- |
| Four drawn versions | Said why in three, "I can't tell" in one | Said why in one, guessed in one, "I can't tell" in two |
| Blocked film, round 1 | Said why | "The film doesn't show why" |
| Blocked film, round 2 | Said why | Linked the act to its result, still not why |
| Finished film, one viewer | Said why | |

The weaker viewer rarely gets the reason, so the pass mark asks it only for the link between the act and its result.

## What a person catches

Viewers answer only what they are asked. A prop that seems to change by itself goes unreported unless a question names it,
which is why question 3 exists. Stills also hide the path of a movement, such as a leap that goes up and sideways before it
goes forward. Show a person every stage in motion.
