# Gamebot: bot Discord dla społeczności kanału

Polski bot Discord w Pythonie (discord.py) z panelem WWW. Jeden proces uruchamia bota i panel, dane trzyma w jednym pliku SQLite.

## Co potrafi

| Moduł | Komendy / działanie |
|---|---|
| 🛡️ Moderacja | `/ban` `/unban` `/kick` `/wycisz` `/odcisz` `/ostrzez` `/ostrzezenia` `/usun-ostrzezenie` `/sprawy` `/wyczysc` `/slowmode` `/zablokuj` `/odblokuj`. Ostrzeżenia eskalują automatycznie (domyślnie: 3 = wyciszenie 1 h, 5 = kick, 7 = ban). |
| 🤖 Automod | spam, zaproszenia na inne serwery, linki spoza listy, zakazane słowa (łapie też `k.u.r.w.a`, `1d10ta`, polskie znaki), masowe oznaczenia, CAPS LOCK |
| 📜 Logi | usunięte/edytowane wiadomości, wejścia i wyjścia, zmiany ról i pseudonimów, kanały głosowe, bany |
| 👋 Powitania | wiadomość + grafika powitalna, pożegnania, DM do nowej osoby, autorole, `/powitanie-test` |
| 🔐 Weryfikacja | `/weryfikacja-panel`: przycisk albo przycisk + kod (captcha) |
| 🎭 Role | `/role-panel`: role do wyboru przyciskami albo menu |
| 🎫 Tickety | `/ticket-panel`, prywatny kanał, `/ticket dodaj/usun/zamknij`, zapis rozmowy na kanał logów i do autora |
| ⭐ Poziomy | XP za wiadomości i czas na głosowych, karta `/poziom`, `/ranking`, role-nagrody (`/xp nagroda`) |
| 🪙 Ekonomia | `/portfel` `/daily` (seria = bonus) `/praca` `/przelej` `/sklep` `/kup` `/ekwipunek` `/bogacze`, sklep z rolami |
| 🎲 Zabawa | `/moneta` `/kosci` `/sloty` `/kpn` `/8ball` `/quiz` (pytania o Nintendo z nagrodą) |
| 🎁 Giveawaye i ankiety | `/giveaway start/zakoncz/losuj-ponownie`, `/ankieta` z przyciskami i czasem trwania |
| 🎵 Muzyka | `/graj` (nazwa, link YouTube/SoundCloud, link Spotify), `/kolejka` `/pomin` `/pauza` `/wznow` `/stop` `/glosnosc` `/miksuj` `/zapetl` |
| 🔔 Powiadomienia | nowe filmy YouTube (bez klucza API), start streamu na Twitchu, `/powiadomienia ...` |
| 📊 Liczniki | `/statystyki-kanaly`: członkowie, online, boosty, subskrypcje YT |
| ⏰ Przypomnienia, eventy | `/przypomnij`, `/event utworz` z zapisami (biorę udział / może / nie), limit miejsc, rezerwa, przypomnienie przed startem |
| 🧠 AI | oznacz bota, a odpowie z kontekstem rozmowy, `/zapytaj`, `/podsumuj` kanał (Claude) |
| 🎮 Nintendo | `/nintendo polacz` łączy konto Nintendo; potem `/nintendo profil`, `/nintendo badge` (grafika z ostatnio granymi), `/nintendo ranking` (ogólny, tydzień, miesiąc, konkretna gra), `/nintendo gra`, `/nintendo tydzien`, ogłoszenia „X zaczął grać w Y”, cotygodniowe podsumowanie, publiczny link do badge'a |
| ⚙️ Konfiguracja | `/konfiguracja pokaz/ustaw/reset` i panel WWW (logowanie przez Discord) |

Komendy administracyjne działają dla roli **admin** (nazwę zmienisz w panelu, sekcja Ogólne), właściciela serwera i osób z uprawnieniem Administrator.

## Statystyki Nintendo: jak to działa

Nintendo nie ma publicznego API, ale aplikacja Nintendo Store pokazuje historię gier z konta: każdy tytuł, łączny czas, liczba dni, pierwsze i ostatnie uruchomienie oraz dni z ostatniego tygodnia. Bot korzysta z tych samych adresów co aplikacja.

1. Osoba wpisuje `/nintendo polacz`, loguje się na stronie Nintendo (bot nie widzi hasła) i wkleja skopiowany link `npf…://auth#…`.
2. Bot zapisuje zaszyfrowany token (ważny ok. 2 lata) i co 6 godzin pobiera historię. Codzienne dane z ostatniego tygodnia zbiera na bieżąco, więc z czasem ma też historię miesięczną.
3. `/nintendo prywatnosc` ukrywa statystyki przed innymi, `/nintendo odlacz` usuwa wszystko.

Działa dla Switch i Switch 2. To nieoficjalny interfejs: Nintendo może go zmienić, wtedy trzeba będzie zaktualizować `src/gamebot/nintendo.py`. Badge jest też dostępny jako obrazek pod adresem `PUBLIC_URL/badge/nintendo/<ID_Discord>.png` (opcja `?tryb=top` pokazuje najczęściej grane), więc można go wkleić np. na stronę albo do OBS.

## 1. Założenie aplikacji bota (Discord Developer Portal)

1. Wejdź na <https://discord.com/developers/applications> → **New Application**, nazwij bota.
2. Zakładka **Bot**: kliknij **Reset Token**, skopiuj token do `.env` jako `DISCORD_TOKEN`. Niżej włącz trzy **Privileged Gateway Intents**: *Presence*, *Server Members*, *Message Content*.
3. Zakładka **OAuth2**: skopiuj **Client ID** i **Client Secret** do `DISCORD_CLIENT_ID` i `DISCORD_CLIENT_SECRET`. W **Redirects** dodaj `PUBLIC_URL/callback`, np. `https://1-2-3-4.sslip.io/callback` (i `http://localhost:8080/callback` do testów lokalnych).
4. Zaproś bota: zaloguj się do panelu i kliknij swój serwer w sekcji „Dodaj bota”, albo otwórz
   `https://discord.com/oauth2/authorize?client_id=TWOJE_CLIENT_ID&permissions=8&scope=bot+applications.commands`.
5. W ustawieniach serwera przesuń rolę bota **nad** role, które ma nadawać (role-nagrody, weryfikacja, sklep).

## 2. Hosting za darmo 24/7: Oracle Cloud Always Free

Najlepsza darmowa opcja dla bota z muzyką i panelem to maszyna **Oracle Cloud Always Free** (ARM Ampere, do 4 rdzeni i 24 GB RAM, bez limitu czasu). Rejestracja wymaga karty do weryfikacji, ale za zasoby z oznaczeniem *Always Free* nic nie płacisz. Darmowe hostingi typu Render czy Replit usypiają aplikację, więc bot by się rozłączał.

1. Załóż konto na <https://www.oracle.com/cloud/free/>, utwórz instancję **VM.Standard.A1.Flex** (np. 2 OCPU, 12 GB) z obrazem **Ubuntu 24.04**, zapisz klucz SSH.
2. W **Virtual Cloud Network → Security List** dodaj reguły ruchu przychodzącego TCP 80 i 443 (dla panelu). Na maszynie odblokuj je też w firewallu:
   ```bash
   sudo iptables -I INPUT 6 -p tcp --dport 80 -j ACCEPT && sudo iptables -I INPUT 6 -p tcp --dport 443 -j ACCEPT
   sudo netfilter-persistent save
   ```
3. Zainstaluj Dockera i pobierz bota:
   ```bash
   curl -fsSL https://get.docker.com | sudo sh && sudo usermod -aG docker $USER && newgrp docker
   git clone https://github.com/pankubaka/analizator.git && cd analizator/discord-bot
   cp .env.example .env && nano .env
   ```
4. Uzupełnij `.env`. Adres panelu za darmo z HTTPS: użyj `IP-Z-KRESKAMI.sslip.io`, np. dla IP `1.2.3.4`:
   `PANEL_DOMAIN=1-2-3-4.sslip.io` i `PUBLIC_URL=https://1-2-3-4.sslip.io` (ten sam adres + `/callback` dodaj w Discord Developer Portal).
5. Uruchom:
   ```bash
   docker compose --profile https up -d --build
   docker compose logs -f bot
   ```
   Aktualizacja: `git pull && docker compose --profile https up -d --build`. Dane (baza, okładki gier) są w `discord-bot/data/`, warto je czasem skopiować.

Alternatywa: dowolny komputer, który i tak działa cały czas (Raspberry Pi 4/5, stary laptop). Wtedy `docker compose up -d` bez profilu `https`, a panel jest pod `http://localhost:8080`.

## 3. Klucze opcjonalne

- **AI** (`ANTHROPIC_API_KEY`): klucz z <https://platform.claude.com>. Model ustawisz w `AI_MODEL`, domyślnie `claude-opus-5-5`. Limit pytań na osobę dziennie jest w panelu (sekcja AI).
- **Twitch** (`TWITCH_CLIENT_ID`, `TWITCH_CLIENT_SECRET`): aplikacja na <https://dev.twitch.tv/console/apps> (OAuth Redirect: `http://localhost`, kategoria: Chat Bot).
- **YouTube**: powiadomienia o nowych filmach działają bez klucza (kanał RSS). Klucz `YOUTUBE_API_KEY` (Google Cloud Console → YouTube Data API v3) jest potrzebny tylko do licznika subskrypcji.

## 4. Pierwsze kroki na serwerze

1. `/konfiguracja ustaw sekcja:Logi pole:channel_id wartosc:#logi`, albo wszystko wygodniej w panelu (`/panel`).
2. `/powiadomienia youtube kanal_yt:@TwojKanal kanal:#nowe-filmy rola:@Powiadomienia`
3. `/weryfikacja-panel rola:@Gracz`, `/role-panel tytul:"Twoje gry" role:@Zelda @Mario @Pokemon`, `/ticket-panel`
4. Sekcja **Nintendo** w panelu: ustaw kanał ogłoszeń, a społeczność niech wpisze `/nintendo polacz`.

## Muzyka: ważne

Muzyka korzysta z `yt-dlp`. YouTube często blokuje adresy IP serwerowni (w tym Oracle), wtedy `/graj` odpowie, że serwis zablokował pobieranie. Pomaga aktualizacja `yt-dlp` (`uv lock --upgrade-package yt-dlp` i przebudowa) albo uruchomienie bota na domowym łączu. Linki Spotify są zamieniane na wyszukiwanie tego utworu na YouTube.

## Rozwój

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format .
uv run gamebot          # bot + panel (czyta .env)
```

Struktura: `src/gamebot/cogs/` (moduły bota), `guild_config.py` (wszystkie ustawienia serwera, jedno źródło dla komend i panelu), `web/` (panel FastAPI), `nintendo.py` + `nintendo_service.py` (statystyki Nintendo), `images.py` (karty i badge).
