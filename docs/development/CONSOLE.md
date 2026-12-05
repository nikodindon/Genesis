# Console native Debian et Windows Terminal

Sur TTY1 dans QEMU, garder `TERM=linux`. Le noyau dessine la console sur le
framebuffer/KMS ; le terminal ne devient pas truecolor parce que la surface vidéo
accepte des pixels RGB. La palette du VT est limitée, et la police PSF chargée
détermine les glyphes disponibles (nettement moins qu'une police Windows).
En SSH depuis Windows Terminal, laisser OpenSSH négocier `TERM` ; la police,
le zoom, les couleurs et la sélection dépendent alors du terminal Windows.

## Profil conseillé

```bash
printf 'TERM=%s\n' "$TERM"; tty; stty size; locale charmap; tput colors
GENESIS_CONSOLE=ascii GENESIS_OAUTH_HEADLESS=1 ~/.local/bin/genesis
```

Genesis choisit déjà les bordures ASCII avec `TERM=linux`. `GENESIS_CONSOLE=unicode`
permet de comparer sans changer `TERM`. Le profil ASCII simplifie les bordures,
pas les textes des réponses. À 80×25, `F4` ouvre le tableau de bord sans réduire
le transcript ; à partir de 96 colonnes, il est aussi visible à droite. `Tab` change
le focus, `Page Up/Down` parcourt la conversation, `Ctrl+End` rejoint la fin et
`Échap` ferme les modales. `/tool 1` ouvre les détails JSON de la ligne `Tool #1` ;
`/tool` affiche le dernier résultat. Les réponses terminées utilisent un sous-ensemble
Markdown sans liens actifs, chargement d'images ni HTML interprété ; le flux en cours
reste en texte et le texte sauvegardé ne change pas.

## Police PSF et palette : essais réversibles sur la VM

Quitter Genesis et exécuter **sur le TTY Debian, pas sur l'hôte ni dans un PTY SSH** :

```bash
find /usr/share/consolefonts -name '*.psf*' | sort
saved_font=$(mktemp)
sudo setfont -O "$saved_font"   # sauvegarde la police et la table Unicode chargées
sudo setfont /usr/share/consolefonts/Lat15-TerminusBold16.psf.gz  # si présent
printf 'ASCII +--+    Unicode: ┌──┐ │ └──┘    Accents: é à ç\n'
stty size
sudo setfont "$saved_font"      # restauration
rm -- "$saved_font"
```

Si le répertoire est vide, `kbd` et `console-setup` peuvent être installés **dans la
VM seulement**. Choisir une variante Terminus latine présente, avec 16 px de hauteur
pour commencer ; vérifier accents et traits avant d'augmenter la taille. Une police
plus haute réduit le nombre de lignes. Si `setfont -O` échoue, ne pas modifier la
police sans connaître sa restauration. Ne rendre le réglage persistant via
`dpkg-reconfigure console-setup` qu'après validation ; noter les anciens choix,
ou sauvegarder `/etc/default/console-setup` avant modification et le restaurer si besoin.

Pour un essai sans modifier la table RGB du VT :

```bash
( trap 'setterm --default' EXIT; setterm --foreground white --background black; read -r )
```

Cela rétablit les attributs par défaut à la sortie, pas une palette RGB personnalisée.
Pour éviter de perdre une palette personnalisée, ne pas écrire de séquences OSC de
palette. Les couleurs de Genesis restent approximatives sur `TERM=linux`.

## Résolution

`stty size` mesure les cellules, pas les pixels. Dans la VM, inspecter les modes
proposés (`ls /sys/class/drm/`, puis `cat /sys/class/drm/card*-*/modes` si présents).
Le zoom d'affichage QEMU peut agrandir l'image sans changer ses cellules. Pour un
essai KMS, éditer **une seule fois** la ligne du noyau dans GRUB (`e`), ajouter
`video=NOM_DU_CONNECTEUR:1024x768` en remplaçant le nom par celui détecté (sans
préfixe `cardN-`), puis démarrer avec Ctrl+X. Si le pilote ignore le mode ou si le
rendu est mauvais, redémarrer la VM sans cette édition. Ne pas modifier le GRUB de
l'hôte. La disponibilité des modes et des glyphes reste à mesurer sur le vrai QEMU.
