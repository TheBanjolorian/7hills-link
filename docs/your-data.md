# What 7Hills Link sends, and what you choose

<!-- 7Net copies this page to its wiki once an hour (README, The page about your data): it takes the
     figure below, adds its own looks, and turns each link to a file here into the exact lines of the
     latest release. A link names what it is about after the #: a function, Class.function, a constant,
     or first..last. tests/test_data_page.py fails when Link sends something that is not written here.
     Keep the class names and the ids. -->

<figure>

<p class="ver">This page is kept with the app's code. <a href="https://github.com/TheBanjolorian/7hills-link/commits/main/docs/your-data.md">See every change to it on GitHub</a>.</p>

<p class="lead">7Hills Link reads your own game and sends part of it to 7Net, so your party can find you and your second screen works. How much is up to you. This page lists every kind of data, what it is for, and what you miss if you keep it to yourself.</p>

<ul class="facts">
<li><strong>Nothing about your game leaves your PC until you press Connect this PC.</strong></li>
<li><strong>Org Command starts with two things:</strong> your name, and that you are in the game. It sees more only if you choose Full.</li>
<li><strong>The code is open.</strong> Each kind of data below links to the lines that send it, and <a href="#open-code">you can check us yourself</a>.</li>
</ul>

<p class="toc"><a href="#what-leaves">What leaves</a> <a href="#sharing">How much the org sees</a> <a href="#switch-off">What you can switch off</a> <a href="#open-code">Open code</a> <a href="#change-your-mind">Change your mind</a></p>

<h2 id="what-leaves">What stays, and what leaves</h2>

<div class="cross">
<div class="stays">
<h3>Stays on your PC</h3>
<ul>
<li>Your aUEC balance</li>
<li>Pictures of your screen</li>
<li>Every other line in the game's log</li>
<li>The passphrase to the game's telemetry</li>
<li>What the mining scanner reads</li>
<li>What your Stream Deck shows</li>
</ul>
<p>Link never reads the game's memory and never touches Easy Anti-Cheat.</p>
</div>
<div class="goes">
<h3>Goes to 7Net</h3>
<ul>
<li class="flow"><span>The place you are at</span> <em>While connected</em></li>
<li class="on"><span>Your ship and your health</span> <em>Not on Off</em></li>
<li class="full"><span>Your exact position and your game server</span> <em>Only on Full</em></li>
<li class="on"><span>Deaths, kills, jumps and contracts from the game's log</span> <em>Starts on</em></li>
<li class="on"><span>The last two minutes, when you die or lose your ship</span> <em>Starts on</em></li>
<li class="on"><span>A copy of your key bindings and game settings</span> <em>Starts on</em></li>
<li class="off"><span>The blueprints you receive</span> <em>Starts off</em></li>
<li class="hold"><span>Your voice, and what you ask the 7Net AI</span> <em>While you hold the key</em></li>
</ul>
</div>
</div>

<h2 id="sharing">Telemetry: how much the org sees</h2>

<p>One switch, Telemetry, near the top of Link's front page. While it is on, you choose what Org Command sees: Online only, or Ship and health. Change it whenever you like, also in the middle of a flight. Before Link 0.62.0 it was called Sharing, and the choices Off, Online and Full.</p>

<table class="share">
<thead><tr><th scope="col"></th><th scope="col">Off</th><th scope="col">On, Online only <span class="meta">You start here</span></th><th scope="col">On, Ship and health</th></tr></thead>
<tbody>
<tr><th scope="row">The game's telemetry</th><td>Stays on your PC</td><td>Sent to 7Net</td><td>Sent to 7Net</td></tr>
<tr><th scope="row">Org Command sees</th><td>Nothing</td><td>Your name, and that you are in the game</td><td>Also your ship, seat, health and where you are</td></tr>
<tr><th scope="row">The dashboard shows</th><td>Nothing from Link. Discord can still show that you play</td><td>That you are in the game, on which shard and for how long</td><td>Also your ship, and your game server with its players and FPS</td></tr>
<tr><th scope="row">Your map</th><td>The place you are at, such as Daymar</td><td>The place you are at, such as Daymar</td><td>A dot where you stand, and the way to your waypoint</td></tr>
<tr class="miss"><th scope="row">What you miss</th><td>Your own Live page is empty, and your party does not see your ship. Org Command does not know you are on. You have to call for help yourself</td><td>Org Command knows you are on, but not where, or that your ship is going down</td><td>Nothing</td></tr>
</tbody>
</table>

<ul class="notes">
<li><strong>The same in all three:</strong> Cockpit and the Stream Deck with your own ship, callouts, voice, chat and the AI.</li>
<li><strong>A party</strong> you join sees your ship while Telemetry is on, as its leader has chosen. It sees your health only if you have said yes to that too, on the party's page.</li>
<li><strong>An SOS</strong> shows where you are to everyone who can see it, until it closes.</li>
<li><strong>Off sends no telemetry.</strong> Your ship, your health and the black box stay on your PC, from Link 0.57.0. Your place is still sent, because it comes from the game's log and not from the telemetry. To send nothing at all, quit Link or unlink the PC. <a href="../src/sevenhills_link/sharing.py#Choice.held">Code</a></li>
<li><strong>7Hills can pause it for everyone.</strong> Then Link sends no telemetry for anybody, as on Off, and your choice is kept until it starts again.</li>
</ul>

<h2 id="switch-off">What you can switch off</h2>

<p>Each has its own switch in Link. Switch one off and that kind of data stops at once.</p>

<table class="data">
<thead><tr><th scope="col">What is sent</th><th scope="col">What you get for it</th><th scope="col">Who sees it, and for how long</th><th scope="col">If you keep it off</th></tr></thead>
<tbody>
<tr><th scope="row"><strong>Exact position</strong> Latitude, longitude, height and heading. <span class="meta">Starts on, works only on Full. <a href="../src/sevenhills_link/location.py#Tracker.snapshot">Code</a></span></th>
<td>A dot where you stand, and how far and which way to a waypoint.</td>
<td>Those who see your place. Only the latest is kept, and these spots for you alone: where you left your ships, for a day, and where you last died, until the next time. Your party sees the ships if you turn that on.</td>
<td>The map shows the place, not the spot. No direction to a waypoint.</td></tr>
<tr><th scope="row"><strong>Game log</strong> Deaths, destroyed ships, who was aboard, jumps, places, the shard you join, and the game's notices on screen, such as contracts and crimes. The first time also the last 30 days. Other players' names are in these lines. When you destroy a player's ship, or lose yours, that one event also goes at once, for your own Cockpit and Live, with the other player's org. <span class="meta">Starts on. <a href="../src/sevenhills_link/gamelog.py#MARKS">Code</a></span></th>
<td>My record, the leaderboard, and a battle report after a fight.</td>
<td>Members read the reports. The records behind them are for those with Intel access. The lines are not kept, what 7Net reads from them is kept for good.</td>
<td>My record stays empty, and reports miss what only you saw. Other members' logs can still name you.</td></tr>
<tr><th scope="row"><strong>Black box</strong> The last two minutes of your ship and body, when you die, go down, lose your ship or press Save. <span class="meta">Starts on. <a href="../src/sevenhills_link/blackbox.py#build">Code</a></span></th>
<td>A replay of what broke first, and when.</td>
<td>You and the crew of that ship. 90 days.</td>
<td>No replay. Nothing else changes. While Telemetry is off, nothing is recorded.</td></tr>
<tr><th scope="row"><strong>Settings backup</strong> Key bindings, graphics, sound, control profiles and user.cfg, each time the game closes. The passphrase to the game's telemetry is taken out first. <span class="meta">Starts on, under Assist, Backup. <a href="../src/sevenhills_link/game/private.py#without..for_upload">Code</a></span></th>
<td>Your setup back after a reinstall, or on a new PC.</td>
<td>Only you. No end date.</td>
<td>The backup stays on this PC only. If the disk dies, it is gone.</td></tr>
<tr><th scope="row"><strong>Blueprints</strong> The log's line for each blueprint you receive. <span class="meta">Starts off. <a href="../src/sevenhills_link/blueprints.py#parse_line">Code</a></span></th>
<td>Your blueprint list fills itself.</td>
<td>You, and others if your profile allows it. Until you delete them.</td>
<td>You add your blueprints by hand.</td></tr>
</tbody>
</table>

<h2 id="connected">What comes with being connected</h2>

<p>These have no switch of their own, except that turning Telemetry off stops the first. Quit Link or unlink the PC, and they all stop.</p>

<table class="data three">
<thead><tr><th scope="col">What is sent</th><th scope="col">What you get for it</th><th scope="col">Who sees it, and for how long</th></tr></thead>
<tbody>
<tr><th scope="row"><strong>Ship and body</strong> Ship, hull, shields, power, fuel, gear, doors, lights, warnings, weapons, speed, altitude and heading. Your seat, and whether you walk, float or fly. Health, oxygen, pulse, hunger, thirst, body temperature and intoxication, and the air around you. The game's FPS and ping. With Ship and health also your crime stat and the contract you track. When the game sends nothing, the reason why. What a patch adds to the game's telemetry stays on your PC until it is written here. <span class="meta">Not sent while Telemetry is off. <a href="../src/sevenhills_link/outgoing.py#SENT..for_upload">Code</a></span></th>
<td>Your Live page, Cockpit and your phone, and your crew's view of the ship.</td>
<td>You. Your party, as its leader has chosen, and your health only if you have said yes to that. Org Command on Full. 24 hours.</td></tr>
<tr><th scope="row"><strong>Your place</strong> The station, moon or planet you are at, the game's own number for it, the jurisdiction, whether you are landed, flying or on foot, where you are jumping, and your shard. <span class="meta"><a href="../src/sevenhills_link/location.py#Tracker.snapshot">Code</a></span></th>
<td>Friends and your party find you on the map.</td>
<td>Friends, your party and event squad, unless you hide from them. Org Command on Full. Only the latest is kept, and the spots above: your ships and your last death.</td></tr>
<tr><th scope="row"><strong>What you carry, and your contract</strong> The item in each slot, and the contract you follow with its objectives. <span class="meta"><a href="../src/sevenhills_link/loadout.py#Loadout.snapshot">Code</a> <a href="../src/sevenhills_link/contracts.py#Contracts.snapshot">Code</a></span></th>
<td>The loadout and contract cards in Cockpit.</td>
<td>Only you. Only the latest is kept.</td></tr>
<tr><th scope="row"><strong>Your comms</strong> Muted or not, the volume, your channels and who talks on them, your talk keys, whether the talk key is held for your VC channel and how you talk there, and the names of your microphone and headphones. While Chat is open under Live on 7Net, also the players you can talk to. <span class="meta"><a href="../src/sevenhills_link/voicenet.py#VoiceNets.comms_payload">Code</a></span></th>
<td>See your comms, mute them and talk from Live on 7Net, and mute them from your phone.</td>
<td>Only you. Never saved.</td></tr>
<tr><th scope="row"><strong>This PC</strong> Its name, the Windows version, Link's version, a random number for the installation, and the key and one-time codes that sign it in. <span class="meta"><a href="../src/sevenhills_link/api.py#device_name..start_link">Code</a></span></th>
<td>You can tell your PCs apart, and unlink the right one.</td>
<td>You and the admins.</td></tr>
</tbody>
</table>

<p class="note">Link also asks GitHub for new versions, when it starts and every six hours. GitHub then sees your IP address, as any website you open does. <a href="../src/sevenhills_link/updater.py#check">Code</a></p>

<h2 id="only-when-you-press">Only when you press</h2>

<div class="pairs">
<div><h3>Voice</h3>
<p>Your microphone, while you hold a talk button: a key, or a button in Cockpit, on your Stream Deck or on your Live page. The last you can switch off in Settings, Voice. It is encrypted on your PC. Our voice server passes it on, has no key to it and records nothing. <a href="../src/sevenhills_link/api.py#get_voice_token">Code</a></p></div>
<div><h3>The 7Net AI</h3>
<p>Microsoft turns your question into text while you hold the key. Anthropic writes the answer, and OpenAI searches our articles. Your ship and place go along, so that the answer fits. With Telemetry off, 7Net does not know your ship. We keep the text for 90 days, and no sound. <a href="../src/sevenhills_link/api.py#ai_ask">Code</a></p></div>
<div><h3>Chat and status</h3>
<p>What you write, to the people in that chat. And when you change it, whether you are Online, Do not disturb, Hidden or Offline. <a href="../src/sevenhills_link/api.py#set_presence..chat_send">Code</a></p></div>
<div><h3>SOS</h3>
<p>Where you are, to everyone who can see your SOS, until it closes.</p></div>
<div><h3>Your answers and choices</h3>
<p>Your answer when Org Command asks for help. And the choices 7Net has to follow: how much you share, whom you mute or block, your own voice groups, and whether your crew may control your ship. Also the ship keys on your Stream Deck: mark my ship, and the way back to the one you picked. <a href="../src/sevenhills_link/api.py#dispatch_answer">Code</a></p></div>
</div>

<h2 id="open-code">Open code: check us instead of trusting us</h2>

<p class="big">An app that reads your game asks for a lot of trust, and you should not have to give it blindly. What Link does on your PC is written in code that anyone can read, and GitHub builds the app from that code.</p>

<ol class="steps">
<li><strong>The code</strong> <span>Public on GitHub. Every version, every change, and when it was made.</span></li>
<li><strong>The build</strong> <span>GitHub's own machines turn that code into the app. With a GitHub account you can read the log.</span></li>
<li><strong>The fingerprint</strong> <span>Each release has a SHA-256 checksum beside it. Change one byte and it no longer fits.</span></li>
<li><strong>Your PC</strong> <span>Link checks the fingerprint before it installs an update. No match, no install.</span></li>
</ol>

<p class="btns"><a class="solid" href="https://github.com/TheBanjolorian/7hills-link">Read the code</a> <a href="https://github.com/TheBanjolorian/7hills-link/actions/workflows/build.yml">Watch it being built</a> <a href="https://github.com/TheBanjolorian/7hills-link/releases">Releases and checksums</a></p>

<h3>You do not read code?</h3>
<p>Ask someone who does, and who is not in 7Hills. Send them <a href="../src/sevenhills_link/outgoing.py#SENT..for_upload">these lines</a>. They name every value of your ship and body that is sent. What is not named there stays on your PC.</p>

<h3>Check your own copy</h3>
<p>Paste this in PowerShell and compare the answer with <a href="https://github.com/TheBanjolorian/7hills-link/releases">the checksum of your version</a>.</p>
<pre><code>Get-FileHash "$env:LOCALAPPDATA\Programs\7HillsLink\7HillsLink.exe"</code></pre>

<div class="limits">
<h3>What the code cannot show you</h3>
<ul>
<li>What 7Net does with the data once it has arrived. That code is not public. How long we keep it and who sees it, as written here, is our word. The same goes for the keys to the voice channels: 7Net hands them out, and you have our word that we do not use them to listen.</li>
<li>That Windows knows who we are. The app is not signed yet, so Windows warns you the first time you start it. We are waiting for the certificate.</li>
</ul>
</div>

<h2 id="change-your-mind">If you change your mind</h2>

<div class="pairs three">
<div><h3>Unlink the PC</h3>
<p>In Link, or under <a href="https://www.7hills.space/profile?tab=pcs">PCs in your profile</a>. 7Net accepts nothing more from it.</p></div>
<div><h3>Keep your name out of battle reports</h3>
<p>Under Privacy in <a href="https://www.7hills.space/profile">your profile</a>. You become "a 7Hills pilot".</p></div>
<div><h3>Found something that is not on this page?</h3>
<p>Then we have made a mistake. Tell us on Discord, or <a href="https://github.com/TheBanjolorian/7hills-link/issues">open an issue on GitHub</a>.</p></div>
</div>

<h2 id="other-apps">Our other two apps</h2>

<p><strong>7Hills Deck</strong> talks only to 7Hills Link and the game, inside your PC. It sends nothing to 7Net on its own. <a href="https://github.com/TheBanjolorian/7hills-deck">Read the code</a></p>
<p><strong>The iCUE widget</strong> (a beta that is not handed out any more) only reads from 7Hills Link, inside your PC. It sends nothing anywhere and cannot control your ship. <a href="../src/sevenhills_link/widgetfeed.py#answer">Code</a></p>
<p><strong>Hangar Link</strong> reads your RSI hangar when you press Sync, and shows you every change before anything is saved. Its code is not on GitHub yet. <a href="https://www.7hills.space/plugin">What it reads</a></p>

</figure>
