# Página de download: hospedagem e domínio próprio

A página fica em `docs/` e é servida pelo **GitHub Pages**, que é gratuito e já vem com HTTPS. O botão "Baixar para
Windows" consulta a API do GitHub e aponta para o instalador da **release mais recente**. Se a API não responder, ele
usa o link fixo da v0.3.0.

## 1. Ativar a URL provisória (sem domínio)

Depois que o código estiver no `main`:

```powershell
gh api -X POST repos/Imacse/selecktus/pages -f "source[branch]=main" -f "source[path]=/docs"
```

A URL provisória fica: **https://imacse.github.io/selecktus/**

## 2. Registrar um domínio

O registro é pago e quem faz é você, no site do registrador. Duas opções comuns:

- **.com.br:** registro.br. Exige CPF/CNPJ e custa cerca de R$ 40 por ano. Exemplo: `selecktus.com.br`.
- **.com / .app / .dev:** qualquer registrador, como Cloudflare Registrar, Porkbun ou Namecheap. Os domínios `.app` e
  `.dev` já exigem HTTPS, o que o GitHub Pages atende.

## 3. Configurar o DNS no registrador

Exemplo para `selecktus.com.br`; troque pelo seu domínio:

| Tipo  | Nome / Host | Valor |
|-------|-------------|-------|
| A     | `@`         | `185.199.108.153` |
| A     | `@`         | `185.199.109.153` |
| A     | `@`         | `185.199.110.153` |
| A     | `@`         | `185.199.111.153` |
| AAAA  | `@`         | `2606:50c0:8000::153` |
| AAAA  | `@`         | `2606:50c0:8001::153` |
| AAAA  | `@`         | `2606:50c0:8002::153` |
| AAAA  | `@`         | `2606:50c0:8003::153` |
| CNAME | `www`       | `imacse.github.io` |

Recomendado: verifique o domínio na sua conta do GitHub para ninguém mais poder usá-lo no Pages. Vá em GitHub >
Settings > Pages > **Add a domain**. O GitHub mostra um registro **TXT**, `_github-pages-challenge-imacse.<domínio>`,
para você adicionar no DNS.

## 4. Ligar o domínio ao site

```powershell
# grava docs/CNAME com o domínio e publica
Set-Content -Encoding ascii docs\CNAME "selecktus.com.br"
git add docs/CNAME; git commit -m "Domínio próprio da página de download"; git push
gh api -X PUT repos/Imacse/selecktus/pages -f "cname=selecktus.com.br"
```

A propagação do DNS leva de minutos a algumas horas. Quando o GitHub emitir o certificado, ative o HTTPS obrigatório:

```powershell
gh api -X PUT repos/Imacse/selecktus/pages -F "https_enforced=true"
```

Para conferir: `nslookup selecktus.com.br` deve responder com os IPs `185.199.x.153`, e a página deve abrir com o
cadeado em `https://selecktus.com.br`.
