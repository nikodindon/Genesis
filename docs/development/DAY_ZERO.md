# Recette finale First Boot et sauvegarde Day Zero

Le boot WHPX, SSH, OAuth manuel et un tour Luna avec deux outils ont été observés
sur Windows 11 / QEMU 11.1.0 / Debian 13.8. Les étapes ci-dessous ne sont pas déclarées
réussies tant qu'elles n'ont pas été rejouées sur la VM après mise à jour.

1. Démarrer `run-vm.ps1` sans ISO (WHPX par défaut). Confirmer la connexion SSH
   et conserver un shell administratif indépendant avant tout changement TTY.
2. Mettre à jour la VM (`git pull --ff-only origin main` dans `~/Genesis` et
   `bash scripts/qemu/install-genesis-debian.sh`). Vérifier Bubblewrap avec le même
   script et `--check`. Sans PASS, ne pas définir `GENESIS_WORKSPACE`.
3. Tester `connect-oauth.ps1` avec un profil **neuf et dédié** (`-Profile vm-recipe`)
   afin de ne pas toucher au profil quotidien. Pour vérifier l'annulation, faire
   Ctrl+C avant de consentir et vérifier la fermeture du tunnel, puis relancer.
   Un test sur le profil déjà connecté vérifie seulement le chemin « déjà connecté ».
4. Lancer `GENESIS_OPENAI_PROFILE=vm-recipe GENESIS_OAUTH_HEADLESS=1 ~/.local/bin/genesis`.
   Demander à Luna `system_info` puis `disk_info` dans un seul tour et vérifier les
   résumés, `/tool`, `F4`, `/inventory` et `SQLite · saved`. Basculer vers Sol par
   `/models`, vérifier une nouvelle réponse et noter le nom de la session.
5. `/exit` doit rendre Bash. Depuis ce compte, contrôler le statut avec
   `~/.local/bin/genesis-contact --profile vm-recipe status`. Redémarrer **la VM**
   seulement, puis reprendre la session avec `/resume` ; vérifier le consentement
   et l'absence de réexécution des anciens outils. Une fois la fenêtre de
   renouvellement ouverte, avec Genesis fermé, utiliser
   `~/.local/bin/genesis-contact --profile vm-recipe renew` puis `status` et un test
   de conversation. Ne pas forcer de logout si le renouvellement est encore trop tôt.
6. Vérifier TTY2 à TTY6 et SSH. Activer ensuite le marqueur TTY1 selon First Boot ;
   se reconnecter sur TTY1, vérifier le retour à Bash par `/exit`, puis supprimer
   le marqueur depuis SSH et confirmer l'absence d'autostart au prochain login.
   Réactiver uniquement si souhaité. Pas d'autologin.
7. Avant la copie : confirmer que `write_file` et `run_command` restent désactivés.
   Arrêter Debian (`sudo poweroff` **dans la VM**), attendre la fin de QEMU.

Sur Windows, utiliser un répertoire privé **hors Git**, idéalement sur un volume
chiffré. Vérifier l'absence de fichier de backing dans `qemu-img info $disk` :

```powershell
$disk = Join-Path $HOME 'Genesis\vm\genesis-dev.qcow2'
$vault = 'X:\SauvegardesPrivees\Genesis'  # remplacer par un volume privé approprié
$dayZero = Join-Path $vault ("Genesis-Day-Zero-" + (Get-Date -Format yyyyMMdd) + ".qcow2")
New-Item -ItemType Directory -Force $vault | Out-Null
if (Test-Path -LiteralPath $dayZero) { throw 'Day Zero existe déjà' }
qemu-img check $disk
if ($LASTEXITCODE -ne 0) { throw 'Disque source non sain' }
Copy-Item -LiteralPath $disk -Destination $dayZero -ErrorAction Stop
qemu-img check $dayZero
if ($LASTEXITCODE -ne 0) { throw 'Copie non saine' }
Get-FileHash -Algorithm SHA256 $dayZero
```

Conserver le commit, le hash et les résultats de recette séparément, sans URL OAuth
ni credential. Ne jamais publier le QCOW2. La copie peut contenir des jetons : **ne
jamais faire renouveler le même profil par deux clones**. Tester l'intégrité de la
copie sans la démarrer, ou vérifier une restauration isolée sans accès réseau.
