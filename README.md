# my-landing

Сайт-визитка Александра Гераськина на двух языках: английский в корне сайта, русский в `/ru/`. Статические страницы собираются одним скриптом на Python, без зависимостей.

## Сборка

Нужен Python 3.9 или новее.

```bash
python build.py
python -m http.server 8000 --directory dist
```

Сайт откроется на `http://localhost:8000`. Каталог `dist/` пересоздаётся при каждой сборке и в репозиторий не попадает.

Адрес сайта нужен для canonical, hreflang, Open Graph, `robots.txt` и `sitemap.xml`. Он берётся из `site_url` в `content/profile.json`; для разовой сборки его можно переопределить:

```bash
python build.py --site-url https://example.com
```

## Где что менять

| Что | Файл |
| --- | --- |
| Опыт, навыки, сертификаты, контакты | `content/profile.json` |
| Заголовки разделов, title и description | `content/ui.json` |
| Разметка страницы и страницы 404 | `src/templates/` |
| Стили, включая печатную версию | `src/css/site.css` |
| Переключение языка, появление блоков | `src/js/site.js` |
| Резюме в PDF: вёрстка и подписи разделов | `src/templates/resume.html`, блок `resume` в `content/ui.json` |
| Заголовки ответа сервера | `src/static/_headers` |

Текст на двух языках записан рядом: `{ "en": "...", "ru": "..." }`. Строка без перевода показывается одинаково в обеих версиях.

Telegram появится в шапке, в контактах и в разметке Schema.org, когда в `content/profile.json` заполнены оба поля:

```json
"telegram": "https://t.me/username",
"telegram_label": "t.me/username"
```

Сборка остановится с ошибкой, если title выйдет за 30–65 символов, description за 70–160, на странице окажется не один H1 или у картинки не будет `alt`, `width` и `height`.

## Резюме в PDF

Кнопка «Скачать резюме» отдаёт не распечатку страницы, а отдельный документ, написанный под системы автоматического разбора резюме (ATS): одна колонка, без таблиц, иконок и фото, одна сущность на строку (должность, компания, место, период), контакты с подписями и полными ссылками, стандартные названия разделов.

PDF собираются из тех же `content/profile.json` и `content/ui.json` через Chrome и лежат в репозитории (`src/static/Alexander-Geraskin-CV-en.pdf` и `-ru.pdf`). После правки контента или `resume.html` пересоберите их:

```
python tools/make_pdf.py
```

Нужен Google Chrome или Chromium; путь можно передать флагом `--chrome` или переменной `CHROME_PATH`. Если забыть, `build.py` напомнит предупреждением, что PDF устарели, а без самих файлов сборка остановится.

## Изображения

Фото лежит в `src/assets/img/` в WebP двух размеров: 320 и 512 пикселей. Картинка для превью ссылки `og.webp` (1200×630) снята со страницы `tools/og.html`: откройте её в браузере и сохраните снимок в этом размере, если поменяете имя или подпись.

## Публикация

Сайт должен лежать в корне домена: ссылки на файлы идут от `/assets/`, а `robots.txt` и `sitemap.xml` ищутся в корне.

Cloudflare Pages и Netlify: команда сборки `python build.py`, каталог публикации `dist`. Файл `_headers` они читают сами.

### Beget и другой хостинг с Apache

Заголовки задаёт файл `.htaccess`, который сборка кладёт в `dist/` рядом со страницами.

1. В панели Beget создайте сайт и прикрепите к нему домен. Без этого домен показывает заглушку «Домен не прилинкован ни к одной из директорий».
2. Выпустите для домена бесплатный сертификат Let's Encrypt и включите перенаправление с HTTP на HTTPS.
3. Соберите сайт: `python build.py`.
4. Залейте содержимое `dist/`, а не саму папку, в `public_html` сайта через файловый менеджер панели или по SFTP. Проверьте, что залит `.htaccess`: это скрытый файл, и часть программ его пропускает. Файл `_headers` на Apache не нужен.
5. При каждом обновлении удаляйте старую папку `assets/` на сервере: имена файлов в ней меняются вместе с содержимым.

Домен `gerask.in` прикреплён к тому же сайту. Правило в `.htaccess` отправляет запросы к `gerask.in` и `www.gerask.in` на адрес из `site_url` с кодом 301 и сохраняет путь.

После заливки проверьте заголовки ответа:

```bash
curl -sI https://example.com/
```

В ответе должны быть `Strict-Transport-Security` и `Content-Security-Policy`. У любого файла из `/assets/` должен быть `Cache-Control: public, max-age=31536000, immutable`. Если у страницы заголовки есть, а у файлов из `/assets/` нет, статику отдаёт Nginx в обход Apache и `.htaccess` на неё не действует: это меняется в настройках сайта или через поддержку хостинга.

### Свой сервер

На своём сервере те же заголовки задаются в его конфигурации. Фрагмент для Nginx, без путей к сертификату:

```nginx
server {
    listen 443 ssl http2;
    server_name example.com;
    root /var/www/my-landing/dist;
    error_page 404 /404.html;

    gzip on;
    gzip_types text/css text/javascript image/svg+xml application/xml text/plain;

    add_header Strict-Transport-Security "max-age=31536000" always;
    add_header Content-Security-Policy "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'" always;
    add_header X-Frame-Options "DENY" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;

    location /assets/ {
        add_header Cache-Control "public, max-age=31536000, immutable" always;
        add_header X-Content-Type-Options "nosniff" always;
    }
}
```

Имена файлов в `/assets/` содержат хеш содержимого, поэтому год кеша безопасен: после правки файл получает новое имя.

GitHub Pages не подходит, если нужен максимальный балл: там нельзя задать свои заголовки, а статика кешируется на десять минут.

## Проверка в seo-analyzer

Обе страницы проходят все 39 проверок [seo-analyzer](https://github.com/pchars/seo-analyzer), когда сайт отдаётся по HTTPS и HTTP/2 с заголовками из `_headers`. Так было проверено на локальном сервере; на настоящем хостинге результат нужно перепроверить. От хостинга, а не от кода, зависят восемь проверок: HTTPS, версия TLS, HSTS, HTTP/2, заголовки безопасности, кеш статики, сжатие и время ответа.

Политика CSP запрещает встроенные стили и скрипты. Атрибут `style` и `<script>` с кодом внутри страницы работать не будут: стили пишутся в `site.css`, скрипты в `site.js`.

## Шрифт

Manrope, лицензия SIL Open Font License 1.1. Файлы лежат в `src/assets/fonts/`.
