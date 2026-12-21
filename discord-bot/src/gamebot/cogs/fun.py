"""Minigames: coin flip, dice, slots, rock-paper-scissors, 8ball, Nintendo quiz."""

import random

import discord
from discord import app_commands
from discord.ext import commands

from gamebot.bot import COLOR_ERR, COLOR_OK, GameBot, embed, err
from gamebot.cogs.economy import add_balance, try_spend

SLOT_SYMBOLS = ["🍄", "⭐", "🍒", "🪙", "🐢", "👑"]
SLOT_WEIGHTS = [30, 20, 20, 15, 10, 5]
SLOT_PAYOUT = {"🍄": 3, "⭐": 5, "🍒": 5, "🪙": 8, "🐢": 12, "👑": 25}

EIGHTBALL = [
    "Zdecydowanie tak.",
    "Bez wątpienia.",
    "Raczej tak.",
    "Gwiazdy mówią: tak.",
    "Zapytaj później.",
    "Nie mogę teraz przewidzieć.",
    "Lepiej nie mówić.",
    "Nie licz na to.",
    "Moje źródła mówią: nie.",
    "Bardzo wątpliwe.",
    "It's dangerous to go alone… ale tak.",
    "Szansa jak na shiny Pokémona.",
]

QUIZ = [
    ("W którym roku wyszło Nintendo Switch?", ["2017", "2016", "2018", "2015"]),
    ("Jak nazywa się brat Mario?", ["Luigi", "Wario", "Toad", "Yoshi"]),
    ("Jak ma na imię księżniczka z serii Zelda?", ["Zelda", "Peach", "Daisy", "Rosalina"]),
    ("Kto jest głównym bohaterem serii The Legend of Zelda?", ["Link", "Zelda", "Ganon", "Epona"]),
    ("Który Pokémon ma numer 001 w Pokédexie?", ["Bulbasaur", "Pikachu", "Charmander", "Mew"]),
    (
        "Jak nazywa się wyspiarski szop-przedsiębiorca z Animal Crossing?",
        ["Tom Nook", "K.K. Slider", "Isabelle", "Blathers"],
    ),
    ("W jakiej grze malujesz mapę atramentem?", ["Splatoon", "Pikmin", "Kirby", "Metroid"]),
    ("Jak nazywa się łowczyni nagród z serii Metroid?", ["Samus Aran", "Ridley", "Kraid", "Fox"]),
    ("Jaki kolor ma Yoshi w klasycznej wersji?", ["Zielony", "Czerwony", "Niebieski", "Żółty"]),
    ("Kto stworzył Mario?", ["Shigeru Miyamoto", "Satoru Iwata", "Hideo Kojima", "Masahiro Sakurai"]),
    ("Jak nazywa się kraina w The Legend of Zelda: Breath of the Wild?", ["Hyrule", "Termina", "Koholint", "Lorule"]),
    ("Która konsola Nintendo miała dwa ekrany?", ["Nintendo DS", "Game Boy", "Wii", "GameCube"]),
    ("Jak nazywa się różowa kulka, która wciąga przeciwników?", ["Kirby", "Jigglypuff", "Puffball", "Meta Knight"]),
    ("Kto jest głównym złoczyńcą serii Super Mario?", ["Bowser", "Wario", "King K. Rool", "Kamek"]),
    (
        "Jak nazywa się seria, w której kapitan Olimar zbiera małe stworki?",
        ["Pikmin", "Chibi-Robo", "Kirby", "Starfox"],
    ),
    ("W którym roku wyszło Nintendo Switch 2?", ["2025", "2024", "2026", "2023"]),
]

QUIZ_REWARD = 50


class QuizView(discord.ui.View):
    def __init__(self, user_id: int, answers: list[str], correct: str):
        super().__init__(timeout=20)
        self.user_id = user_id
        self.correct = correct
        self.answered = False
        for answer in answers:
            button = discord.ui.Button(label=answer, style=discord.ButtonStyle.secondary)
            button.callback = self._make_callback(answer)
            self.add_item(button)

    def _make_callback(self, answer: str):
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user.id != self.user_id:
                await interaction.response.send_message(
                    embed=err("To nie Twój quiz! Odpal swój: /quiz"), ephemeral=True
                )
                return
            self.answered = True
            for child in self.children:
                assert isinstance(child, discord.ui.Button)
                child.disabled = True
                if child.label == self.correct:
                    child.style = discord.ButtonStyle.success
                elif child.label == answer:
                    child.style = discord.ButtonStyle.danger
            if answer == self.correct:
                await add_balance(interaction.client.db, interaction.guild_id, self.user_id, QUIZ_REWARD)  # type: ignore[attr-defined]
                result = embed(description=f"✅ Dobrze! +{QUIZ_REWARD} 🪙", color=COLOR_OK)
            else:
                result = embed(description=f"❌ Niestety. Poprawna odpowiedź: **{self.correct}**", color=COLOR_ERR)
            await interaction.response.edit_message(embeds=[interaction.message.embeds[0], result], view=self)  # type: ignore[union-attr]
            self.stop()

        return callback


class Fun(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot

    async def _bet(self, interaction: discord.Interaction, stake: int) -> bool:
        if stake <= 0:
            return True
        if not await try_spend(self.bot.db, interaction.guild_id, interaction.user.id, stake):
            await interaction.response.send_message(
                embed=err("Za mało monet na taką stawkę. `/portfel`"), ephemeral=True
            )
            return False
        return True

    @app_commands.command(name="moneta", description="Rzut monetą (opcjonalnie o stawkę)")
    @app_commands.choices(
        strona=[app_commands.Choice(name="orzeł", value="orzeł"), app_commands.Choice(name="reszka", value="reszka")]
    )
    @app_commands.guild_only()
    async def coin(
        self,
        interaction: discord.Interaction,
        strona: app_commands.Choice[str] | None = None,
        stawka: app_commands.Range[int, 0] = 0,
    ) -> None:
        result = random.choice(["orzeł", "reszka"])
        if strona is None:
            await interaction.response.send_message(embed=embed(description=f"🪙 Wypadł **{result}**!"))
            return
        if not await self._bet(interaction, stawka):
            return
        won = strona.value == result
        if won and stawka:
            await add_balance(self.bot.db, interaction.guild_id, interaction.user.id, stawka * 2)
        text = (
            f"🪙 Wypadł **{result}**. "
            + ("Wygrywasz" if won else "Przegrywasz")
            + (f" {stawka} 🪙." if stawka else "!")
        )
        await interaction.response.send_message(embed=embed(description=text, color=COLOR_OK if won else COLOR_ERR))

    @app_commands.command(name="kosci", description="Rzut kośćmi, np. 2d6")
    async def dice(self, interaction: discord.Interaction, kosci: str = "1d6") -> None:
        try:
            count_s, sides_s = kosci.lower().split("d")
            count, sides = int(count_s or 1), int(sides_s)
            assert 1 <= count <= 20 and 2 <= sides <= 1000
        except (ValueError, AssertionError):
            await interaction.response.send_message(
                embed=err("Format: `2d6` (1-20 kości, 2-1000 ścianek)."), ephemeral=True
            )
            return
        rolls = [random.randint(1, sides) for _ in range(count)]
        await interaction.response.send_message(
            embed=embed(description=f"🎲 {' + '.join(map(str, rolls))} = **{sum(rolls)}**")
        )

    @app_commands.command(name="sloty", description="Jednoręki bandyta")
    @app_commands.guild_only()
    async def slots(self, interaction: discord.Interaction, stawka: app_commands.Range[int, 1, 100000]) -> None:
        if not await self._bet(interaction, stawka):
            return
        reels = random.choices(SLOT_SYMBOLS, weights=SLOT_WEIGHTS, k=3)
        if reels[0] == reels[1] == reels[2]:
            win = stawka * SLOT_PAYOUT[reels[0]]
        elif len(set(reels)) == 2:
            win = int(stawka * 1.5)
        else:
            win = 0
        if win:
            await add_balance(self.bot.db, interaction.guild_id, interaction.user.id, win)
        text = f"🎰 | {' | '.join(reels)} |\n" + (f"Wygrana: **{win}** 🪙" if win else f"Przegrana: {stawka} 🪙")
        await interaction.response.send_message(embed=embed(description=text, color=COLOR_OK if win else COLOR_ERR))

    @app_commands.command(name="kpn", description="Kamień, papier, nożyce z botem")
    @app_commands.choices(wybor=[app_commands.Choice(name=n, value=n) for n in ("kamień", "papier", "nożyce")])
    @app_commands.guild_only()
    async def rps(
        self, interaction: discord.Interaction, wybor: app_commands.Choice[str], stawka: app_commands.Range[int, 0] = 0
    ) -> None:
        if not await self._bet(interaction, stawka):
            return
        bot_choice = random.choice(["kamień", "papier", "nożyce"])
        beats = {"kamień": "nożyce", "papier": "kamień", "nożyce": "papier"}
        if bot_choice == wybor.value:
            outcome, payout = "Remis!", stawka
        elif beats[wybor.value] == bot_choice:
            outcome, payout = "Wygrywasz!", stawka * 2
        else:
            outcome, payout = "Przegrywasz!", 0
        if payout:
            await add_balance(self.bot.db, interaction.guild_id, interaction.user.id, payout)
        await interaction.response.send_message(
            embed=embed(description=f"Ty: **{wybor.value}** • Bot: **{bot_choice}**\n{outcome}")
        )

    @app_commands.command(name="8ball", description="Magiczna kula odpowie na pytanie")
    async def eightball(self, interaction: discord.Interaction, pytanie: str) -> None:
        await interaction.response.send_message(
            embed=embed(description=f"❓ {pytanie}\n🎱 **{random.choice(EIGHTBALL)}**")
        )

    @app_commands.command(name="quiz", description="Pytanie z wiedzy o Nintendo (nagroda w monetach)")
    @app_commands.guild_only()
    async def quiz(self, interaction: discord.Interaction) -> None:
        question, answers = random.choice(QUIZ)
        correct = answers[0]
        shuffled = random.sample(answers, len(answers))
        view = QuizView(interaction.user.id, shuffled, correct)
        await interaction.response.send_message(embed=embed("🧠 Quiz", f"{question}\n\nMasz 20 sekund!"), view=view)


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Fun(bot))
