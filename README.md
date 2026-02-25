# Aplikacja-

## Wymagania (Windows)
- Python 3.10+ (zainstalowany i dostępny w PATH).
- Zewnętrzny moduł `metalsdev_provider.py` z poprawnie skonfigurowanym API (bez tego aplikacja się nie uruchomi).

## Uruchomienie krok po kroku (dokładna instrukcja)
1. **Upewnij się, że masz pliki w jednym folderze:**
   - `goldai_app.py`
   - `metalsdev_provider.py`
   Jeśli `metalsdev_provider.py` jest gdzie indziej, skopiuj go do tego samego katalogu co `goldai_app.py`.

2. **Otwórz PowerShell w katalogu projektu.**
   Najprościej: kliknij prawym przyciskiem w folderze projektu → „Otwórz w terminalu”.

3. **Utwórz wirtualne środowisko i je aktywuj:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
   Jeśli pojawi się błąd o zablokowanych skryptach w PowerShell, użyj jednego z rozwiązań:
   - **Tylko dla bieżącej sesji (polecane):**
     ```powershell
     Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
     ```
     i ponownie uruchom:
     ```powershell
     .\.venv\Scripts\Activate.ps1
     ```
   - **Na stałe dla użytkownika:**
     ```powershell
     Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
     ```
   - **Bez zmiany polityk (CMD):** uruchom zwykły `cmd` i wpisz:
     ```cmd
     .\.venv\Scripts\activate.bat
     ```

4. **Zainstaluj wymagane biblioteki:**
   ```powershell
   pip install pandas pandas_ta mplfinance matplotlib plyer
   ```

5. **Uruchom aplikację:**
   ```powershell
   python goldai_app.py
   ```

## Co powinno się pojawić
- Okno aplikacji z ceną XAU/CHF, decyzją (KUP/SPRZEDAJ/CZEKAJ), statusem oraz wykresem świec.
- Jeśli na starcie nie ma świec, program może wyświetlić komunikat o zbieraniu ticków — poczekaj 2–3 minuty.

## Najczęstsze problemy
1. **Błąd: `ModuleNotFoundError: No module named 'metalsdev_provider'`**
   - Oznacza, że brakuje `metalsdev_provider.py` w folderze.
   - Skopiuj go do katalogu obok `goldai_app.py` i uruchom ponownie.

2. **Aplikacja uruchamia się, ale nie ma danych**
   - Sprawdź, czy `metalsdev_provider.py` ma poprawnie ustawione API (klucz, endpointy).
   - Jeśli API wymaga konfiguracji, zrób ją zgodnie z instrukcją dostawcy.

3. **Brak dźwięku alertu**
   - Dźwięk działa tylko na Windows (moduł `winsound`).
   - Upewnij się, że uruchamiasz na Windows.

4. **Błąd: `SyntaxError` w `metalsdev_provider.py` z tekstem typu `index ...`**
   - To oznacza, że w pliku są wklejone linie z **diffa/patcha** (np. `diff --git`, `index ...`).
   - `metalsdev_provider.py` musi zawierać **czysty kod Pythona**, bez nagłówków diff.
   - Otwórz plik i usuń wszystkie linie zaczynające się od `diff --git`, `index`, `---`, `+++`, `@@`.

## Ograniczenie strat (filtry zbliżone do cBota)
W aplikacji dodano filtry inspirowane strategią z cAlgo (`GoldDailyBias_v2`):
- **Trend EMA200 + EMA50** (`EMA_TREND_PERIOD`, `EMA_EXIT_PERIOD`).
- **Filtr ADX + DI** (`MIN_ADX=25`, `MIN_DI_DIFFERENCE=5.0`) żeby unikać chopu.
- **Filtr ATR% ceny** (`MAX_ATR_PERCENT=1.2`) i **max skok świecy względem ATR** (`MAX_ENTRY_BAR_JUMP_ATR=2.5`).
- **Minimalny dystans ceny od trendu (w ATR)** (`MIN_TREND_DISTANCE_ATR=0.2`).
- **Potwierdzenie sygnału na nowych świecach** (`SIGNAL_CONFIRM_BARS=2`) — licznik nie rośnie co sekundę, tylko przy nowej świecy.
- **Cooldown i limit dzienny** (`COOLDOWN_BARS_AFTER_SIGNAL=1`, `MAX_SIGNALS_PER_DAY=2`).

Dzięki temu aplikacja jest bardziej defensywna i emituje mniej sygnałów w słabych warunkach.
