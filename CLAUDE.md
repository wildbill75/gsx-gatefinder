# GateFinder : notes de travail

Add-on pour MSFS 2020 / 2024 qui affiche les taxiways et le chemin vers la bonne porte et la bonne piste. La 2.1.4 est publiée sur flightsim.to (plus de 6000 téléchargements). La **2.1.5** est en cours.

## Façon de travailler
- Parler **français** (des demandes en anglais sont possibles).
- Ne pas écraser le travail déjà publié : partir de la 2.1.5 de ce dépôt.
- **Aucune mise à jour automatique ni release GitHub** (décidé le 2026-12-14) : les mises à jour passent par flightsim.to, qui les compte dans les téléchargements.
- À **chaque compilation**, livrer un exécutable **et** un installeur classique dans `GateFinder_V<version>\`. `build_release.py` crée aussi `GateFinder_V<version>.zip`, l'archive à publier sur flightsim.to (liste explicite, sans réglages ni caches personnels).
- Commit et push seulement sur demande.
- Ne rien modifier dans l'installation de l'utilisateur (simulateur, dossiers GSX et Community, application en cours) sans accord.
- Ne pas ouvrir de fenêtre de test visible sans prévenir.

## Où est quoi
- `src/main.py` démarre l'application. `gui.py` (fenêtre CustomTkinter), `backend.py` (vol, SimBrief, SimConnect, serveur web port 8420), `taxi_router.py` (itinéraires et lecture BGL), `interoperability_hub.py` (GSX, ATC), `web_security.py`.
- `MSFS_Package/gatefinder-ingame-panel/` : panneau du simulateur, EFB et Web EFB (Coherent GT : pas de `gap` en flex). Les tailles de `layout.json` sont mises à jour par `build_release.py`.
- `airlines_terminals.json` : compagnies par terminal, par aéroport.

## Compiler et tester (Windows uniquement : PyInstaller et Inno Setup 6)
```
python -B build_release.py --seed-zip <zip d'une version précédente, pour les données hors ligne>
python -B tests/test_fixes.py
python -u -B tests/test_server.py
```

## Profils GSX (retirés le 2026-12-14, ne pas réintroduire)
- GateFinder ne crée **aucun** profil GSX : ni en masse, ni à la demande. Il lit seulement ceux de l'utilisateur.
- Raison : les codes compagnies d'un profil ne servent dans GSX qu'au choix de l'équipe au sol et du traiteur, pour peu d'effet et plus de complexité. La version à la demande reste dans l'historique git (`d8b291d`).

## Fait en 2.1.5 (voir aussi `CHANGELOG.md`)
Sélection des taxiways, itinéraire coupé avec la mauvaise piste, blocage au changement de piste, fuite mémoire de l'application, protections du serveur web, lien Web EFB, logos compagnies, polices du panneau.

## À faire
1. Compléter `airlines_terminals.json` pour les aéroports de l'utilisateur, avec les sources. Stansted EGSS est fait (2026-12-14), LFRS ensuite.
2. Plus tard : icône de l'EFB Fenix qui disparaît puis revient (retour au menu Home), à mettre si possible dans ses favoris (il manque une capture ou un choix) ; anti-rebond ou clic droit sur les taxiways (un double-clic s'annule) ; points 4 et 7 du rapport de bug sur l'édition des taxiways à revérifier.
3. Constaté, non demandé : un profil GSX partiel enregistré par l'utilisateur fait que GateFinder ne voit que ces postes.
