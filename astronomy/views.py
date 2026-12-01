from pathlib import Path
import io, uuid
import streamlit as st
import pandas as pd
from psycopg2 import sql
from astronomy.db import (TABLE_LABELS, ALLOWED_TABLES, get_columns, get_keys,
    get_foreign_keys, fetch_table, fetch_record, related_records)
from astronomy.identification import identify_upload

DISPLAY_COLUMNS = {
 "star":["name","right_ascension","declination","apparent_magnitude","absolute_magnitude","distance","temperature","constellation_abbreviation","class_code","system_id"],
 "starsystem":["name"], "catalog":["name","release_year"], "planet":["star_id","planet_letter","mass","orbital_period"],
 "constellation":["name","area"], "spectralclass":["class_code","temperature_range","typical_color"],
 "observation":["observation_date","filter_band","telescope_id"], "observatory":["name","country","altitude"],
 "telescope":["name","aperture","type","observatory_id"], "image":["file_path","center_right_ascension","center_declination","field_of_view","upload_time"],
 "identificationresult":["image_id","star_id","confidence_score","detected_right_ascension","detected_declination"],
 "starcatalog":["star_id","catalog_id","designation"], "observationstar":["observation_id","star_id","measured_magnitude"],
 "mlmodelversion":["model_name","version"]
}

def _label(c):
    return c.replace("_"," ").title()

def _image_path(root, file_path):
    if not file_path: return None
    name=Path(str(file_path)).name
    base=Path(root).resolve()
    if str(file_path).startswith("uploaded_star_images/"):
        return base/"datasets"/"uploaded_star_images"/name
    return base/"datasets"/"star_images"/name

def _show_image(path, caption=None):
    if not path or not path.exists():
        st.caption("Image file is not present in the local datasets directory.")
        return
    if path.suffix.lower() in (".fits",".fit",".fts"):
        try:
            import numpy as np
            from astropy.io import fits
            with fits.open(path,memmap=False) as hdul:
                arr=next((h.data for h in hdul if h.data is not None and h.data.ndim==2),None)
            if arr is None: raise ValueError("No 2D image plane")
            arr=np.asarray(arr,dtype="float32")
            good=arr[np.isfinite(arr)]
            if not good.size: raise ValueError("No finite pixels")
            low,high=np.percentile(good,[0.5,99.5])
            if not np.isfinite(low) or not np.isfinite(high) or high<=low:
                raise ValueError("Image has no usable pixel intensity range")
            scaled=np.clip((arr-low)/(high-low),0,1)
            stretched=np.arcsinh(scaled/0.1)/np.arcsinh(10.0)
            pix=(np.clip(np.nan_to_num(stretched),0,1)*255).astype("uint8")
            from PIL import Image
            st.image(Image.fromarray(pix),caption=caption,use_container_width=True)
        except Exception as e: st.warning(f"Could not render FITS preview: {e}")
    else:
        st.image(str(path),caption=caption,use_container_width=True)
