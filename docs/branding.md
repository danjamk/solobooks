# Customizing solobooks

solobooks ships with a clean, neutral theme. Here's how to make it
yours.

## Colors

All colors are CSS custom properties defined at the top of
`app/static/app.css`. Edit the `:root` block to change them:

```css
:root {
  --sb-accent: #2563eb;        /* links, buttons, active states */
  --sb-accent-hover: #1d4ed8;  /* button hover */
  --sb-accent-subtle: #93c5fd; /* subtle highlights */
  --sb-success: #16a34a;       /* paid badges */
  --sb-warning: #d97706;       /* submitted badges, dev banner */
  --sb-danger: #dc2626;        /* overdue, delete buttons */
  /* ... see app.css for the full list */
}
```

The `.sb-dark` block below `:root` controls dark mode colors.

**Tip:** Pick one accent color and derive hover/subtle from it. The
rest of the palette (surface, border, text) works well as-is with
most accent colors.

## Fonts

The default font stack uses system fonts (`-apple-system`,
`BlinkMacSystemFont`, etc.). To use a custom font:

1. Add a Google Fonts import to `app/templates/base.html`:

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
```

2. Update the CSS variable in `app/static/app.css`:

```css
--sb-font-sans: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
```

## App Name

The name "solobooks" appears in a few places:

| Location | What to change |
|----------|----------------|
| `app/templates/base.html` line 23 | Header logo text |
| `app/templates/base.html` line 54 | Footer text |
| `app/templates/base.html` line 7 | Default page title |
| `app/main.py` line 22 | FastAPI title (shown in /docs) |
| `app/main.py` line 116 | Dashboard page title |

Search for `solobooks` in templates to find them all.

## Logo

The header currently shows the app name as styled text. To use an
image logo:

1. Place your logo in `app/static/` (e.g., `logo.svg`)
2. Edit `app/templates/base.html`, replace:

```html
<a href="/" class="site-logo">solobooks</a>
```

with:

```html
<a href="/" class="site-logo">
  <img src="/static/logo.svg" alt="My Company" height="32">
</a>
```

3. Update `.site-logo` in `app/static/app.css` if needed.

## Invoice PDF Template

The PDF template is at `app/templates/invoice_pdf.html`. It's a
self-contained HTML file with inline CSS (WeasyPrint renders it).

Key customization points:

- **Colors:** Edit the `:root` CSS variables at the top of the file
  (these are independent from the web UI theme)
- **Font:** Change the Google Fonts import and `font-family`
- **Layout:** The template uses a header/parties/table/totals/footer
  structure. Rearrange as needed.
- **Logo:** Add an `<img>` tag in the `.inv-header` div

The template receives these variables from the renderer:
- `company` — your company info (name, display_name, address, etc.)
- `client` — the client being invoiced
- `invoice` — invoice metadata (number, date, total, etc.)
- `lines` — line items (date, description, hours, amount)
- `total_hours`, `hourly_rate` — summary values

## Favicon

Place a `favicon.ico` or `favicon.svg` in `app/static/` and add to
`base.html`:

```html
<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">
```

## Dark Mode

Dark mode is toggled via the moon/sun button in the header. It adds
the `.sb-dark` class to `<html>` and persists the choice in
`localStorage` under the key `sb-dark`.

To change dark mode colors, edit the `.sb-dark { ... }` block in
`app/static/app.css`.

## Chart Colors

The dashboard chart palette is defined in
`app/templates/index.html` in the `initChart()` function:

```javascript
const palette = [
  '#BA7517', '#854F0B', '#A58244', '#3B6D11',
  '#D48A28', '#5C4A38', '#A32D2D', '#2A6B6B',
];
```

Each color is assigned to a client in order. Add more colors if you
have more clients.
