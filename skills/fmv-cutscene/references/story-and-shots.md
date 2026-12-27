# Story and shots

The examples in this skill use one sample story. A lighthouse keeper finds the lamp dead on a foggy night. A giant that
can't stand light is walking over the moor toward the sleeping village. The keeper lights the lamp with the last match,
the beam cuts through the fog and shows the giant, and it turns toward the tower. The film ends on the moor road, where
the game begins.

## What the story has to do

| Rule | Why the viewer needs it |
| --- | --- |
| The reason for the central act is in one picture | Without it the act looks random. Of three drawn treatments tested, one had no viewer who could say why the hero acted, and two had one viewer of two. In the sample, shot 2 holds the match, the dead lamp and the giant |
| Cause and result share a picture | Viewers don't link two things that are cut apart. Show the match, the wick and the lens together as the lamp lights |
| The hero is on screen for the consequence | A big moment with nobody in it reads as scenery. Being visible for 0.8 of the 11.3 s that follow is far too little, and a hero who stands still while nothing threatens them loses the viewer too |
| Something forces the ending | The viewer has to see why the hero leaves at that exact moment. When the danger reached the ground the hero stood on, all six test viewers could say why the hero left |
| The last place is planted early | A new place, new weather and a new enemy in the last shot look like another film: four of six viewers named such a picture the most confusing. Show the enemy in the first shot, and change the weather across the last two |
| A close detail earns its place later | Three close shots of props before anything happens use up the viewer's patience. Keep the one detail that carries the reason, such as the single match |
| Broken things stay broken, and lit things stay lit | A prop that changes with no cause makes the viewer invent one. Once the lamp is lit, the danger is the giant, and nobody wonders about the lamp |

Write the ambitious version of the winning treatment. A picture that seems almost too big to stage is often the reason to
pick it, and blocking it shows within the hour whether it can be done.

## How it differs from a trailer

- It tells one story in order. The tests ask what happened and why, not whether the viewer wants the game.
- It carries no title, slogan or request to buy unless the game asks for one. When a title screen comes next, the film
  needs no text.
- It ends where the game continues. The last shot shows the place the next screen shows and the enemy the player will
  meet, then fades to black.
- Its length, picture shape and hits are wired into the game's code, player and score, so they are inputs.
- It is watched again. It plays at every start, and in the attract loop when the game has one, so it can be skipped and
  has to hold up on the smallest screen.

## Shot list fields (`shots.json`)

| Field | Meaning |
| --- | --- |
| `start` | Seconds. A shot runs until the next begins. Put a cut on a hit, or the hit well inside a shot (0.67 s in was right for a prop slammed home) |
| `see` | Only what is visible |
| `camera` | Place, height, move, and what the viewer must be able to find |
| `sound` | What lands, and when |
| `tells` | The one new thing the viewer knows after this shot |
| `pays` | The shot that uses it, or `"the game"`. A shot that tells nothing new gives its time to one that does |
| `directions`, `world` | Screen directions and facts that hold in every shot; they become the staging tests |

Keep opposing forces moving in opposite screen directions through the whole film. Give a planned shot about 2 s, and an
action the viewer has to feel more: a body straining against a force needs about 0.93 s of hold before it lets go.
