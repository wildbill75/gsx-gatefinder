# GateFinder : notes de travail

Add-on pour MSFS 2020 / 2024 qui affiche les taxiways et le chemin vers la bonne porte et la bonne piste. La 2.1.4 est publiée sur flightsim.to (plus de 6000 téléchargements). La **2.1.5** est en cours.

## Façon de travailler
- Parler **français** (des demandes en anglais sont possibles).
- Ne pas écraser le travail déjà publié : partir de la 2.1.5 de ce dépôt.
- À **chaque compilation**, livrer un exécutable **et** un installeur classique dans `GateFinder_V<version>\`.
- Commit et push seulement sur demande.
- Ne rien modifier dans l'installation de l'utilisateur (simulateur, dossiers GSX et Community, application en cours) sans accord.
- Ne pas ouvrir de fenêtre de test visible sans prévenir.

## Où est quoi
- `src/main.py` démarre l'application. `gui.py` (fenêtre CustomTkinter), `backend.py` (vol, SimBrief, SimConnect, serveur web port 8420), `taxi_router.py` (itinéraires et lecture BGL), `gsx_profile_generator.py`, `interoperability_hub.py` (GSX, ATC), `web_security.py`.
- `MSFS_Package/gatefinder-ingame-panel/` : panneau du simulateur, EFB et Web EFB (Coherent GT : pas de `gap` en flex). Les tailles de `layout.json` sont mises à jour par `build_release.py`.
- `airlines_terminals.json` : compagnies par terminal, par aéroport.

## Compiler et tester (Windows uniquement : PyInstaller et Inno Setup 6)
```
python -B build_release.py --seed-zip <zip d'une version précédente, pour les données hors ligne>
python -B tests/test_fixes.py
python -u -B tests/test_server.py
python -B tests/test_gsx_profiles.py
```

## Profils GSX (décidé, ne pas revenir en arrière)
- Proposés **aéroport par aéroport** (départ et arrivée), jamais en masse ni en silence.
- **Uniquement les codes compagnies.** Passerelle, marshaller, bus, pushback et opérateurs restent à GSX.
- Fichier `<icao>-gatefinder.ini` dans `%APPDATA%\Virtuali\GSX\MSFS`. GSX ne lit pas les noms `gatefinder_<ICAO>.*`.
- Ne jamais réécrire un fichier existant. Ne rien proposer si un profil existe (dossier GSX ou dossier de la scène).
- GateFinder ne relit pas ses propres fichiers comme liste de postes (ils sont partiels).
- Sections : `none N` (affiché « Ramp » par GSX), `parking N`, `gate N`, `gate a N`…, suffixe collé.
- Ne pas inventer de compagnies quand la donnée manque.
- Cartes Navigraph : écartées (stockage interdit par leurs conditions).

## Fait en 2.1.5 (voir aussi `CHANGELOG.md`)
Sélection des taxiways, itinéraire coupé avec la mauvaise piste, blocage au changement de piste, fuite mémoire de l'application, protections du serveur web, lien Web EFB, logos compagnies, polices du panneau, profils GSX à la demande.

## À faire
1. Compléter `airlines_terminals.json` pour les aéroports de l'utilisateur, avec les sources. Stansted EGSS est fait (2026-12-14), LFRS ensuite.
2. Profil GSX essayé en simulateur à Stansted : OK. Le départ puis l'arrivée sont maintenant proposés l'un après l'autre (« Create GSX Profile » ou « Later ») ; à essayer en simulateur.
3. Plus tard : « Jetway airline code » dans GSX, après un essai.
4. Plus tard : icône de l'EFB Fenix qui disparaît puis revient (retour au menu Home), à mettre si possible dans ses favoris (il manque une capture ou un choix) ; anti-rebond ou clic droit sur les taxiways (un double-clic s'annule) ; points 4 et 7 du rapport de bug sur l'édition des taxiways à revérifier.
5. Constaté, non demandé : un profil GSX partiel enregistré par l'utilisateur fait que GateFinder ne voit que ces postes.
6. `README.md` et `USER_MANUAL.md` ne sont pas à jour avec la 2.1.5.
