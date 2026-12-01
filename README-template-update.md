# Shared template visual refresh

This update moves the Streamlit app away from the temporary dark sidebar layout and recreates the shared structure from `app/templates/template.html` in the original Flask repository.

## Files
- `project.py` — uses a top navigation and shared footer.
- `astronomy/theme.py` — loads the original CSS and renders the shared site shell.
- `assets/css/style.css` and `assets/css/custom-style.css` — copied from the original Flask repository.

## Copy original CSS on Windows
If the original Flask repository is at `E:\School\Personal Projects\Website`, run these commands from the `WebsiteStreamlit` folder:

```powershell
New-Item -ItemType Directory -Force .\assets\css
Copy-Item "E:\School\Personal Projects\Website\app\static\css\style.css" .\assets\css\style.css -Force
Copy-Item "E:\School\Personal Projects\Website\app\static\css\custom-style.css" .\assets\css\custom-style.css -Force
```

Then replace `project.py` and add `astronomy\theme.py` from this update.
