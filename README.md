# Fast vs Rörligt Elpris (Home Assistant)

Custom component för Home Assistant som räknar ut om det är billigare med **fast pris** eller **rörligt kvartspris** från Nordpool.

Beräkningen körs exakt per hel kvart (`:00`, `:15`, `:30`, `:45`) via `async_track_time_change` och läser rätt kvartspris från Nordpool-sensorns `today`-lista.

## Funktioner

- **UI-konfiguration (`config_flow`)**: Välj ackumulerad förbrukningssensor, Nordpool-sensor och fast elpris (SEK/kWh).
- **Ändra fast pris i efterhand (`options_flow`)**: Uppdatera fast pris utan att ta bort integrationen.
- **Separata sensorer**:
  - Diff fast vs rörligt för **Timme**, **Dag**, **Vecka**, **Månad** och **År** (`+` = sparat på fast pris, `-` = billigare med rörligt).
  - Ackumulerad **Rörlig kostnad (Dag)** och **Fast kostnad (Dag)**.
  - **Aktivt fast elpris**.
- **Persistens**: Sparar ackumulerade värden och `last_kwh` i Home Assistants `.storage` så inget tappas vid omstart.
- **Wh/kWh-stöd**: Konverterar automatiskt om förbrukningssensorn rapporterar i `Wh`.
- **Manuell nollställning**: Tjänst `el_fast_vs_rorligt.reset_periods` för att nollställa valda perioder.

## Installation via HACS

1. Öppna **HACS → Integrationer**.
2. Klicka på menyn uppe till höger (⋮) → **Anpassade arkiv** (*Custom repositories*).
3. Lägg till URL:en till ditt GitHub-repo och välj kategori **Integration**.
4. Leta upp **Fast vs Rörligt Elpris** och installera.
5. Starta om Home Assistant.

## Konfiguration

1. Gå till **Inställningar → Enheter och tjänster → Lägg till integration**.
2. Sök på **Fast vs Rörligt Elpris**.
3. Ange din ackumulerade förbrukningssensor, din Nordpool-sensor (med `today`-attribut) och ditt fasta elpris i `SEK/kWh`.

*Tips: Se till att ditt fasta elpris och Nordpool-sensorn använder samma prisbas (båda inkl. eller exkl. moms och påslag).*

## Tjänst: Nollställ perioder

Använd `el_fast_vs_rorligt.reset_periods` i **Utvecklarverktyg → Åtgärder**:

```yaml
action: el_fast_vs_rorligt.reset_periods
data:
  periods:
    - day
    - week
  reset_last_kwh: false
```

Tillåtna värden i `periods`: `hour`, `day`, `week`, `month`, `year` eller `all`.
