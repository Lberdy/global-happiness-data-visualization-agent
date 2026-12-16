"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { formatNumber, summarize } from "@/lib/explorer";
import type { ExplorerCountry, ExplorerFilters, ExplorerPayload } from "@/lib/types";
import { ChartIcon, CheckIcon, ChevronDown, CrossIcon, SearchIcon } from "./icons";

function normalize(text: string): string {
  return text
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

function CountryPicker({
  countries,
  selected,
  onChange,
}: {
  countries: ExplorerCountry[];
  selected: string[];
  onChange: (pays: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const handlePointer = (event: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(event.target as Node)) setOpen(false);
    };
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", handlePointer);
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("mousedown", handlePointer);
      document.removeEventListener("keydown", handleKey);
    };
  }, [open]);

  const filtered = useMemo(() => {
    const needle = normalize(query.trim());
    if (!needle) return countries;
    return countries.filter(
      (country) => normalize(country.nom).includes(needle) || country.iso3.toLowerCase().includes(needle),
    );
  }, [countries, query]);

  const toggle = (iso3: string) => {
    onChange(selected.includes(iso3) ? selected.filter((code) => code !== iso3) : [...selected, iso3]);
  };

  const label = selected.length === 0 ? "Tous les pays" : `${selected.length} pays sélectionné${selected.length > 1 ? "s" : ""}`;

  return (
    <div className="countryPicker" ref={boxRef}>
      <button
        type="button"
        className={`countryTrigger${selected.length ? " countryTriggerActive" : ""}`}
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-haspopup="true"
      >
        <span>{label}</span>
        <ChevronDown width={16} height={16} className={open ? "chevronUp" : undefined} />
      </button>

      {open && (
        <div className="countryPopover" role="dialog" aria-label="Choisir des pays">
          <div className="countrySearch">
            <SearchIcon width={15} height={15} aria-hidden />
            <input
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Rechercher un pays…"
              aria-label="Rechercher un pays"
              autoFocus
            />
            {query && (
              <button type="button" className="countrySearchClear" onClick={() => setQuery("")} aria-label="Effacer la recherche">
                <CrossIcon width={13} height={13} />
              </button>
            )}
          </div>
          <div className="countryList" role="group" aria-label="Pays">
            {filtered.map((country) => {
              const checked = selected.includes(country.iso3);
              return (
                <label className={`countryOption${checked ? " countryOptionChecked" : ""}`} key={country.iso3}>
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggle(country.iso3)}
                  />
                  <span className="countryCheck" aria-hidden>
                    {checked && <CheckIcon width={12} height={12} />}
                  </span>
                  <span className="countryName">{country.nom}</span>
                  <span className="countryRegion">{country.region}</span>
                </label>
              );
            })}
            {filtered.length === 0 && <p className="countryEmpty">Aucun pays ne correspond à cette recherche.</p>}
          </div>
          <div className="countryFooter">
            <button type="button" className="countryFooterButton" onClick={() => onChange([])} disabled={!selected.length}>
              Tout désélectionner
            </button>
            <button type="button" className="countryFooterButton" onClick={() => setOpen(false)}>
              Terminé
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export default function ExplorerFilters({
  meta,
  countries,
  filters,
  summary,
  onChange,
  onReset,
}: {
  meta: ExplorerPayload["meta"];
  countries: ExplorerCountry[];
  filters: ExplorerFilters;
  summary: ReturnType<typeof summarize>;
  onChange: (patch: Partial<ExplorerFilters>) => void;
  onReset: () => void;
}) {
  const lastYear = meta.annees[meta.annees.length - 1];
  const firstYear = meta.annees[0];
  const resetDisabled =
    filters.regions.length === 0 &&
    filters.pays.length === 0 &&
    filters.anneeDebut === firstYear &&
    filters.anneeFin === lastYear;

  const selectedCountries = countries.filter((country) => filters.pays.includes(country.iso3));

  const toggleRegion = (region: string) => {
    onChange({
      regions: filters.regions.includes(region)
        ? filters.regions.filter((value) => value !== region)
        : [...filters.regions, region],
    });
  };

  return (
    <section className="filterBar" aria-label="Filtres de l’explorateur">
      <div className="filterBarInner">
        <div className="filterHead">
          <p className="filterSummary">
            <span className="filterSummaryIcon" aria-hidden>
              <ChartIcon width={14} height={14} />
            </span>
            <strong>{summary.lignes.toLocaleString("fr-FR")}</strong> observations ·{" "}
            <strong>{summary.pays}</strong> pays · année de référence {filters.anneeFin}
            {summary.regionTete && (
              <>
                {" "}
                · <strong>{summary.regionTete.region}</strong> en tête ({formatNumber(summary.regionTete.moyenne, 2)})
              </>
            )}
          </p>
          <button type="button" className="filterReset" onClick={onReset} disabled={resetDisabled}>
            Réinitialiser
          </button>
        </div>

        <div className="filterControls">
          <div className="filterGroup">
            <span className="filterLabel" id="filter-period-label">
              Période
            </span>
            <div className="filterYears" role="group" aria-labelledby="filter-period-label">
              <label className="yearField">
                <span>De</span>
                <select
                  value={filters.anneeDebut}
                  onChange={(event) => {
                    const value = Number(event.target.value);
                    onChange({ anneeDebut: value, anneeFin: Math.max(value, filters.anneeFin) });
                  }}
                  aria-label="Année de début"
                >
                  {meta.annees.map((year) => (
                    <option key={year} value={year}>
                      {year}
                    </option>
                  ))}
                </select>
              </label>
              <label className="yearField">
                <span>À</span>
                <select
                  value={filters.anneeFin}
                  onChange={(event) => {
                    const value = Number(event.target.value);
                    onChange({ anneeFin: value, anneeDebut: Math.min(value, filters.anneeDebut) });
                  }}
                  aria-label="Année de fin"
                >
                  {meta.annees.map((year) => (
                    <option key={year} value={year}>
                      {year}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          </div>

          <div className="filterGroup">
            <span className="filterLabel">Pays</span>
            <CountryPicker countries={countries} selected={filters.pays} onChange={(pays) => onChange({ pays })} />
          </div>

          <div className="filterGroup filterGroupRegions">
            <span className="filterLabel">Régions</span>
            <div className="chipRow" role="group" aria-label="Régions">
              <button
                type="button"
                className={`chip${filters.regions.length === 0 ? " chipActive" : ""}`}
                onClick={() => onChange({ regions: [] })}
                aria-pressed={filters.regions.length === 0}
              >
                Toutes
              </button>
              {meta.regions.map((region) => {
                const active = filters.regions.includes(region);
                return (
                  <button
                    type="button"
                    key={region}
                    className={`chip${active ? " chipActive" : ""}`}
                    onClick={() => toggleRegion(region)}
                    aria-pressed={active}
                  >
                    {region}
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        {selectedCountries.length > 0 && (
          <div className="selectedCountries" aria-label="Pays sélectionnés">
            {selectedCountries.map((country) => (
              <button
                type="button"
                key={country.iso3}
                className="countryChip"
                onClick={() => onChange({ pays: filters.pays.filter((code) => code !== country.iso3) })}
                aria-label={`Retirer ${country.nom}`}
              >
                {country.nom}
                <CrossIcon width={11} height={11} />
              </button>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
