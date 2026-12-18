# Caddy reverse proxy

Objectif :

- conserver un backend local configurable sur `127.0.0.1:<port>`
- exposer une URL stable `https://monitoring.mvl`
- servir le portail web hébergé sous Linux

## Architecture cible

- DNS interne : `monitoring.mvl -> IP du serveur`
- backend applicatif : `127.0.0.1:8000` ou autre port configure
- Caddy : ecoute sur `443`
- Caddy reverse proxy vers `127.0.0.1:<port>`

## Option de déploiement sous Linux

Le script de première installation `scripts/linux/bootstrap_debian.sh` désactive les services Caddy et nginx. Cet exemple concerne uniquement les installations où un reverse proxy Caddy est ensuite configuré. Adapter le nom DNS et le port au serveur.

Exemple de `Caddyfile` :

```caddy
monitoring.mvl {
    reverse_proxy 127.0.0.1:8000
}
```

Avec certificat fourni :

```caddy
monitoring.mvl {
    tls /etc/ssl/monitoring/fullchain.pem /etc/ssl/monitoring/privkey.pem
    reverse_proxy 127.0.0.1:8000
}
```

## Export du certificat racine

Avec l’autorité interne de Caddy, l’export web utilise le certificat racine public du serveur. Sous Linux, une copie de secours est actualisée dans `/var/lib/itops/caddy/certs/root.crt` si le compte du service peut y écrire. Cette copie permet de poursuivre les exports si le fichier source devient inaccessible. Un dossier de secours en lecture seule n’empêche pas l’export du certificat courant.

## Bonnes pratiques

- laisser l'application ecouter uniquement sur `127.0.0.1`
- ne pas exposer directement le port backend aux clients
- publier uniquement `443` via le proxy
- vérifier l’URL publique dans le navigateur et la confiance du certificat sur les postes clients
