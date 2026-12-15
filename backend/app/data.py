from __future__ import annotations

import difflib
import re
import unicodedata
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

# French display names keyed by ISO-3 code. The source file uses English names and
# spells Eswatini as "Swaziland" before 2021, so ISO-3 is the stable country key.
PAYS_FR: dict[str, str] = {
    "AFG": "Afghanistan",
    "ALB": "Albanie",
    "DZA": "Algérie",
    "ARG": "Argentine",
    "ARM": "Arménie",
    "AUS": "Australie",
    "AUT": "Autriche",
    "AZE": "Azerbaïdjan",
    "BHR": "Bahreïn",
    "BGD": "Bangladesh",
    "BLR": "Biélorussie",
    "BEL": "Belgique",
    "BLZ": "Belize",
    "BEN": "Bénin",
    "BOL": "Bolivie",
    "BIH": "Bosnie-Herzégovine",
    "BWA": "Botswana",
    "BRA": "Brésil",
    "BGR": "Bulgarie",
    "BFA": "Burkina Faso",
    "BDI": "Burundi",
    "KHM": "Cambodge",
    "CMR": "Cameroun",
    "CAN": "Canada",
    "CAF": "République centrafricaine",
    "TCD": "Tchad",
    "CHL": "Chili",
    "CHN": "Chine",
    "COL": "Colombie",
    "COM": "Comores",
    "COG": "Congo",
    "CRI": "Costa Rica",
    "HRV": "Croatie",
    "CYP": "Chypre",
    "CZE": "Tchéquie",
    "CIV": "Côte d’Ivoire",
    "COD": "République démocratique du Congo",
    "DNK": "Danemark",
    "DOM": "République dominicaine",
    "ECU": "Équateur",
    "EGY": "Égypte",
    "SLV": "Salvador",
    "EST": "Estonie",
    "SWZ": "Eswatini",
    "ETH": "Éthiopie",
    "FIN": "Finlande",
    "FRA": "France",
    "GAB": "Gabon",
    "GMB": "Gambie",
    "GEO": "Géorgie",
    "DEU": "Allemagne",
    "GHA": "Ghana",
    "GRC": "Grèce",
    "GTM": "Guatemala",
    "GIN": "Guinée",
    "HTI": "Haïti",
    "HND": "Honduras",
    "HKG": "Hong Kong",
    "HUN": "Hongrie",
    "ISL": "Islande",
    "IND": "Inde",
    "IDN": "Indonésie",
    "IRN": "Iran",
    "IRQ": "Irak",
    "IRL": "Irlande",
    "ITA": "Italie",
    "JAM": "Jamaïque",
    "JPN": "Japon",
    "JOR": "Jordanie",
    "KAZ": "Kazakhstan",
    "KEN": "Kenya",
    "XKX": "Kosovo",
    "KWT": "Koweït",
    "KGZ": "Kirghizistan",
    "LAO": "Laos",
    "LVA": "Lettonie",
    "LBN": "Liban",
    "LSO": "Lesotho",
    "LBR": "Liberia",
    "LBY": "Libye",
    "LTU": "Lituanie",
    "LUX": "Luxembourg",
    "MDG": "Madagascar",
    "MWI": "Malawi",
    "MYS": "Malaisie",
    "MDV": "Maldives",
    "MLI": "Mali",
    "MLT": "Malte",
    "MRT": "Mauritanie",
    "MUS": "Maurice",
    "MEX": "Mexique",
    "MNG": "Mongolie",
    "MNE": "Monténégro",
    "MAR": "Maroc",
    "MOZ": "Mozambique",
    "MMR": "Myanmar",
    "NAM": "Namibie",
    "NPL": "Népal",
    "NLD": "Pays-Bas",
    "NZL": "Nouvelle-Zélande",
    "NIC": "Nicaragua",
    "NER": "Niger",
    "NGA": "Nigéria",
    "XNC": "Chypre du Nord",
    "MKD": "Macédoine du Nord",
    "NOR": "Norvège",
    "OMN": "Oman",
    "PAK": "Pakistan",
    "PAN": "Panama",
    "PRY": "Paraguay",
    "PER": "Pérou",
    "PHL": "Philippines",
    "POL": "Pologne",
    "PRT": "Portugal",
    "KOR": "Corée du Sud",
    "MDA": "Moldavie",
    "ROU": "Roumanie",
    "RUS": "Russie",
    "RWA": "Rwanda",
    "SAU": "Arabie saoudite",
    "SEN": "Sénégal",
    "SRB": "Serbie",
    "SLE": "Sierra Leone",
    "SGP": "Singapour",
    "SVK": "Slovaquie",
    "SVN": "Slovénie",
    "SOM": "Somalie",
    "ZAF": "Afrique du Sud",
    "SSD": "Soudan du Sud",
    "ESP": "Espagne",
    "LKA": "Sri Lanka",
    "PSE": "Palestine",
    "SWE": "Suède",
    "CHE": "Suisse",
    "TWN": "Taïwan",
    "TJK": "Tadjikistan",
    "TZA": "Tanzanie",
    "THA": "Thaïlande",
    "TGO": "Togo",
    "TTO": "Trinité-et-Tobago",
    "TUN": "Tunisie",
    "TKM": "Turkménistan",
    "TUR": "Turquie",
    "UGA": "Ouganda",
    "UKR": "Ukraine",
    "ARE": "Émirats arabes unis",
    "GBR": "Royaume-Uni",
    "USA": "États-Unis",
    "URY": "Uruguay",
    "UZB": "Ouzbékistan",
    "VEN": "Venezuela",
    "VNM": "Viêt Nam",
    "YEM": "Yémen",
    "ZMB": "Zambie",
    "ZWE": "Zimbabwe",
}

COLONNES: list[str] = [
    "annee",
    "rang",
    "pays",
    "score",
    "ic_bas",
    "ic_haut",
    "pib",
    "soutien",
    "sante",
    "liberte",
    "generosite",
    "corruption",
    "dystopia",
    "region",
    "iso3",
]

COLONNES_NUMERIQUES: list[str] = [
    "score",
    "rang",
    "ic_bas",
    "ic_haut",
    "pib",
    "soutien",
    "sante",
    "liberte",
    "generosite",
    "corruption",
    "dystopia",
]

COLONNES_GROUPEMENT: list[str] = ["pays", "annee", "region", "iso3"]

COLONNES_COMPOSANTES: list[str] = [
    "pib",
    "soutien",
    "sante",
    "liberte",
    "generosite",
    "corruption",
    "dystopia",
]

# Column definitions shown to the model and exposed by the metadata tool.
DEFINITIONS: dict[str, str] = {
    "annee": "Année de l'édition (2019 à 2025).",
    "rang": "Rang officiel du pays pour l'année considérée (1 = meilleur score).",
    "pays": "Nom du pays en français (nom d'affichage normalisé).",
    "score": "Score du bonheur (échelle de Cantril, environ 0 à 8) : plus il est élevé, plus le pays est heureux.",
    "ic_bas": "Borne inférieure de l'intervalle de confiance à 95 % du score.",
    "ic_haut": "Borne supérieure de l'intervalle de confiance à 95 % du score.",
    "pib": "Contribution du PIB par habitant au score (en points de score, pas un PIB brut).",
    "soutien": "Contribution du soutien social au score (en points de score).",
    "sante": "Contribution de l'espérance de vie en bonne santé au score (en points de score).",
    "liberte": "Contribution de la liberté de faire ses choix de vie au score (en points de score).",
    "generosite": "Contribution de la générosité au score (en points de score).",
    "corruption": "Contribution de la perception de la corruption au score (en points de score) : une valeur plus élevée signifie une corruption perçue plus faible.",
    "dystopia": "Contribution du niveau de référence « Dystopia » et du résidu au score (en points de score).",
    "region": "Région géographique (10 régions).",
    "iso3": "Code pays ISO-3, identifiant stable d'un pays d'une année à l'autre.",
}

REQUIRED_COLUMNS = set(COLONNES)


def normaliser_texte(value: Any) -> str:
    text = str(value).strip().replace("’", "'").replace("–", "-").replace("—", "-")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]+", " ", text).strip().lower()
    return text


def _suggestions(value: str, candidates: Iterable[str], n: int = 4) -> list[str]:
    return difflib.get_close_matches(value, list(candidates), n=n, cutoff=0.35)


class HappinessData:
    """Cleaned, read-only view of the global happiness dataset."""

    def __init__(self, csv_path: str | Path):
        self.csv_path = Path(csv_path)
        if not self.csv_path.exists():
            raise FileNotFoundError(f"Dataset introuvable : {self.csv_path}")

        raw = pd.read_csv(self.csv_path, encoding="utf-8")
        missing = REQUIRED_COLUMNS - set(raw.columns)
        if missing:
            raise ValueError(f"Colonnes manquantes dans le dataset : {sorted(missing)}")
        if raw["annee"].isna().any() or raw["iso3"].isna().any():
            raise ValueError("Année ou code ISO-3 manquant dans le dataset.")

        frame = raw[COLONNES].copy()
        frame["annee"] = frame["annee"].astype(int)
        frame["rang"] = frame["rang"].astype(int)
        for col in COLONNES_NUMERIQUES:
            frame[col] = frame[col].astype(float)
        for col in ("pays", "region", "iso3"):
            frame[col] = frame[col].astype(str).str.strip()

        # Keep the source label for lookups, then replace display names with French
        # names and unify Eswatini / Swaziland under the same ISO-3 code.
        self._source_names = raw["pays"].astype(str).str.strip()
        frame["pays"] = frame["iso3"].map(self._pays_fr).fillna(frame["pays"])
        if frame.duplicated(subset=["iso3", "annee"]).any():
            raise ValueError("Plusieurs lignes pour un même pays (iso3) et une même année.")

        self.df: pd.DataFrame = frame.reset_index(drop=True)
        self.years: list[int] = sorted(int(y) for y in self.df["annee"].unique())
        self.regions: list[str] = sorted(self.df["region"].unique().tolist())
        self.countries: dict[str, str] = (
            self.df[["iso3", "pays"]].drop_duplicates().sort_values("pays").set_index("iso3")["pays"].to_dict()
        )

        # Alias -> ISO-3 lookup: ISO codes, French names and original source names.
        aliases: dict[str, str] = {}
        for iso, name_fr in self.countries.items():
            for alias in (iso, name_fr):
                aliases[normaliser_texte(alias)] = iso
        for iso, source_name in zip(raw["iso3"], self._source_names):
            aliases[normaliser_texte(source_name)] = str(iso).strip().upper()
        # A few common shortcuts used in French prompts.
        shortcuts = {
            "usa": "USA",
            "etats unis d amerique": "USA",
            "royaume uni": "GBR",
            "uk": "GBR",
            "grande bretagne": "GBR",
            "coree": "KOR",
            "republique de coree": "KOR",
            "cote d ivoire": "CIV",
            "turkiye": "TUR",
            "vietnam": "VNM",
            "laos": "LAO",
            "moldavie": "MDA",
            "republique de moldavie": "MDA",
            "russie": "RUS",
            "federation de russie": "RUS",
            "hong kong ras de chine": "HKG",
            "taiwan province de chine": "TWN",
            "republique democratique du congo": "COD",
            "rdc": "COD",
            "dr congo": "COD",
        }
        aliases.update({normaliser_texte(key): value for key, value in shortcuts.items()})
        self._alias_to_iso = aliases
        self._region_by_norm = {normaliser_texte(region): region for region in self.regions}

    @staticmethod
    def _pays_fr(iso: object) -> str | None:
        return PAYS_FR.get(str(iso).strip().upper())

    # ------------------------------------------------------------------ lookups
    def resolve_countries(self, values: Iterable[str]) -> tuple[list[str], list[str], list[str]]:
        """Return (ISO codes, unknown input values, suggestions) for country names."""
        found: list[str] = []
        unknown: list[str] = []
        suggestions: list[str] = []
        french_names = sorted(self.countries.values())
        for value in values:
            key = normaliser_texte(value)
            iso = self._alias_to_iso.get(key)
            if iso is None:
                unknown.append(str(value))
                suggestions.extend(_suggestions(key, [normaliser_texte(n) for n in french_names]))
                continue
            if iso not in found:
                found.append(iso)
        # Convert normalized suggestions back to readable display names.
        by_norm = {normaliser_texte(name): name for name in french_names}
        readable = []
        for suggestion in suggestions:
            readable.append(by_norm.get(suggestion, suggestion))
        return found, unknown, list(dict.fromkeys(readable))

    def resolve_regions(self, values: Iterable[str]) -> tuple[list[str], list[str], list[str]]:
        found: list[str] = []
        unknown: list[str] = []
        suggestions: list[str] = []
        for value in values:
            key = normaliser_texte(value)
            region = self._region_by_norm.get(key)
            if region is None:
                unknown.append(str(value))
                suggestions.extend(_suggestions(key, [normaliser_texte(r) for r in self.regions]))
            elif region not in found:
                found.append(region)
        by_norm = {normaliser_texte(region): region for region in self.regions}
        readable = [by_norm.get(s, s) for s in suggestions]
        return found, unknown, list(dict.fromkeys(readable))

    # ----------------------------------------------------------------- metadata
    def metadata(self) -> dict[str, Any]:
        df = self.df
        countries_per_year = df.groupby("annee")["iso3"].nunique().to_dict()
        years_per_country = df.groupby("iso3")["annee"].nunique()
        return {
            "nb_lignes": int(len(df)),
            "colonnes": COLONNES,
            "colonnes_numeriques": COLONNES_NUMERIQUES,
            "colonnes_groupement": COLONNES_GROUPEMENT,
            "annees": self.years,
            "nb_pays": len(self.countries),
            "nb_regions": len(self.regions),
            "regions": self.regions,
            "pays_par_annee": {str(k): int(v) for k, v in sorted(countries_per_year.items())},
            "pays_presents_toutes_annees": int((years_per_country == len(self.years)).sum()),
            "definitions": DEFINITIONS,
            "notes": [
                "Le panneau est déséquilibré : le nombre de pays varie selon l'année. Les comparaisons dans le temps doivent tenir compte des pays effectivement présents.",
                "Les six composantes (pib, soutien, sante, liberte, generosite, corruption) plus dystopia totalisent le score à 0,003 près. Ce sont des contributions au score, pas des indicateurs bruts.",
                "Une contribution corruption plus élevée signifie une corruption perçue plus faible.",
                "Le rang est fourni par le jeu de données ; il peut légèrement différer d'un tri recalculé sur le score.",
                "Eswatini (anciennement Swaziland) est unifié sous le code ISO3 SWZ. La base de données ne contient pas la ligne SWZ pour 2022.",
            ],
        }

    def overview(self, top_n: int = 5) -> dict[str, Any]:
        df = self.df
        latest = max(self.years)
        latest_df = df[df["annee"] == latest]
        top = latest_df.nsmallest(top_n, "rang")[["rang", "pays", "iso3", "score", "region"]]
        return {
            "meta": {
                "nb_lignes": int(len(df)),
                "nb_pays": len(self.countries),
                "nb_regions": len(self.regions),
                "annees": [min(self.years), max(self.years)],
                "derniere_annee": latest,
                "nb_pays_derniere_annee": int(latest_df["iso3"].nunique()),
            },
            "top_pays": [
                {
                    "rang": int(row.rang),
                    "pays": row.pays,
                    "iso3": row.iso3,
                    "score": round(float(row.score), 3),
                    "region": row.region,
                }
                for row in top.itertuples(index=False)
            ],
            "exemples": [
                "Compare les 10 pays les plus heureux en 2025.",
                "Comment le score de la France a-t-il évolué depuis 2019 ?",
                "Quelles régions affichent le score moyen le plus élevé en 2025 ?",
                "Décompose le score de la Finlande en 2025.",
            ],
        }
