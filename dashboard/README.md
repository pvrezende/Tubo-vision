# Dashboard estático

Este diretório contém a aplicação de dashboard em React construída com Vite. Ele não faz parte do backend-nem do frontend principal; em vez disso o service `api` poderá
montar esses arquivos estáticos em `/dashboard` e o nginx utilizado no deploy assinala o mesmo diretório.

A interface exibe estatísticas de inspeções (aprovado/reprovado) obtidas via API e pode consumir também
os resultados push do *backend-middleware* através de requests simples HTTP. É basicamente um cliente
de visualização leve independente.

## 🛠️ Como usar

O projeto é um típico app React+Vite. Se quiser desenvolver localmente, navegue até a pasta:

```bash
cd tubovision-capilar-system/dashboard
npm install
npm run dev     # servidor de desenvolvimento local (Vite - porta 5173, apenas para desenvolvimento isolado)
```

A pasta de saída após build é `dist/`.

Para criar a versão de produção:

```bash
npm run build
```

O conteúdo de `dist/` pode ser servido por qualquer servidor estático (nginx, Caddy, etc.) ou copiado para
o diretório referenciado por `STATIC_DASHBOARD_PATH` na aplicação `api`.

## 🐳 Docker

O `Dockerfile` fornece um container multi‑stage que compila a aplicação e, em seguida, expõe apenas os
arquivos estáticos via nginx.

```bash
docker build -t tubovision-dashboard .
# depois rode com: docker run -p 8080:80 tubovision-dashboard
```

O `nginx.conf` especifíca configurações básicas de cache e fallback para `index.html`.

## 📁 Estrutura

```
dashboard/
├── Dockerfile
├── index.html
├── nginx.conf        # usado na imagem Docker de produção
├── package.json
├── style.css
├── vite.config.js
└── src/              # código React minimalista
```

## 🚀 Uso em produção

O serviço `api` do projeto monta este diretório em `/dashboard` se `STATIC_DASHBOARD_PATH` apontar
para ele ou para uma cópia dos arquivos de `dist/`. Assim, basta construir o front e reiniciar o container
`api` para que o dashboard esteja disponível em `http://<host>/dashboard`.

Também é possível hospedar o conteúdo independentemente e apontar os links/documentação para a URL externa.

## 📝 Observações

- Não há backend específico dentro desta pasta; todas as chamadas de dados são feitas diretamente ao `api` ou
  `backend-middleware`.
- Caso você altere dependências ou atualize React/Vite, lembre-se de reconstruir a imagem Docker se estiver usando
  o container.

---

Manter este README atualizado dá clareza a quem precisar trabalhar com a interface estática do dashboard.
- ⚠️ Este dashboard NÃO utiliza mais o frontend antigo em localhost:5173.
- A aplicação principal atualmente roda via serviço `dashboard` exposto na porta 8082.