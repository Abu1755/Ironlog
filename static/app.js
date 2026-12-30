(() => {
  const KG_TO_LB = 2.2046226218;
  const LB_TO_KG = 0.45359237;
  const KM_TO_MI = 0.6213711922;
  const MI_TO_KM = 1.609344;
  const STORAGE_KEY = "gym_unit";

  let currentUnit = localStorage.getItem(STORAGE_KEY) === "imperial" ? "imperial" : "metric";

  function fmt(num, decimals = 1) {
    const rounded = Number(num.toFixed(decimals));
    return Number.isInteger(rounded) ? String(rounded) : String(rounded);
  }

  function formatPace(minutes, km, unit) {
    const dist = unit === "imperial" ? km * KM_TO_MI : km;
    if (!dist || dist <= 0) return "";
    const minPerUnit = minutes / dist;
    const totalSec = Math.round(minPerUnit * 60);
    const m = Math.floor(totalSec / 60);
    const s = String(totalSec % 60).padStart(2, "0");
    return `${m}:${s} /${unit === "imperial" ? "mi" : "km"}`;
  }

  function applyUnitToDisplays(unit) {
    document.querySelectorAll("[data-set-unit]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.setUnit === unit);
    });

    document.querySelectorAll("[data-kg]").forEach((el) => {
      const kg = parseFloat(el.dataset.kg);
      if (Number.isNaN(kg)) return;
      el.textContent = unit === "imperial" ? `${fmt(kg * KG_TO_LB)} lb` : `${fmt(kg)} kg`;
    });

    document.querySelectorAll("[data-km]").forEach((el) => {
      const km = parseFloat(el.dataset.km);
      if (Number.isNaN(km)) return;
      el.textContent = unit === "imperial" ? `${fmt(km * KM_TO_MI, 2)} mi` : `${fmt(km, 2)} km`;
    });

    document.querySelectorAll("[data-pace-min][data-pace-km]").forEach((el) => {
      const min = parseFloat(el.dataset.paceMin);
      const km = parseFloat(el.dataset.paceKm);
      el.textContent = formatPace(min, km, unit);
    });

    document.querySelectorAll('[data-unit-label="weight"]').forEach((el) => {
      el.textContent = unit === "imperial" ? "lb" : "kg";
    });

    document.querySelectorAll('[data-unit-label="distance"]').forEach((el) => {
      el.textContent = unit === "imperial" ? "mi" : "km";
    });

    const hiddenUnit = document.getElementById("unit-system-input");
    if (hiddenUnit) {
      hiddenUnit.value = unit;
    }
  }

  function populateEditInputsFromData(unit) {
    document.querySelectorAll("input[data-input-kg]").forEach((input) => {
      const raw = input.dataset.inputKg;
      if (!raw) return;
      const kg = parseFloat(raw);
      if (Number.isNaN(kg)) return;
      input.value = unit === "imperial" ? fmt(kg * KG_TO_LB) : fmt(kg);
    });

    document.querySelectorAll("input[data-input-km]").forEach((input) => {
      const raw = input.dataset.inputKm;
      if (!raw) return;
      const km = parseFloat(raw);
      if (Number.isNaN(km)) return;
      input.value = unit === "imperial" ? fmt(km * KM_TO_MI, 2) : fmt(km, 2);
    });
  }

  function convertLiveInputs(prevUnit, nextUnit) {
    if (prevUnit === nextUnit) return;
    document.querySelectorAll('input[name="weight"]').forEach((input) => {
      if (input.type === "hidden" || input.value === "") return;
      const val = parseFloat(input.value);
      if (Number.isNaN(val)) return;
      input.value = nextUnit === "imperial" ? fmt(val * KG_TO_LB) : fmt(val * LB_TO_KG);
    });

    document.querySelectorAll('input[name="distance"]').forEach((input) => {
      if (input.type === "hidden" || input.value === "") return;
      const val = parseFloat(input.value);
      if (Number.isNaN(val)) return;
      input.value = nextUnit === "imperial" ? fmt(val * KM_TO_MI, 2) : fmt(val * MI_TO_KM, 2);
    });
  }

  function setUnit(nextUnit) {
    const prevUnit = currentUnit;
    currentUnit = nextUnit === "imperial" ? "imperial" : "metric";
    localStorage.setItem(STORAGE_KEY, currentUnit);
    convertLiveInputs(prevUnit, currentUnit);
    applyUnitToDisplays(currentUnit);
  }

  document.querySelectorAll("[data-set-unit]").forEach((btn) => {
    btn.addEventListener("click", () => setUnit(btn.dataset.setUnit));
  });

  // Initial render
  populateEditInputsFromData(currentUnit);
  applyUnitToDisplays(currentUnit);

  // Dynamic rows on /log
  const entriesList = document.getElementById("entries-list");
  if (entriesList) {
    const addRow = (templateId) => {
      const tpl = document.getElementById(templateId);
      if (!tpl) return;
      const clone = tpl.content.cloneNode(true);
      entriesList.appendChild(clone);
      applyUnitToDisplays(currentUnit);
      const lastInput = entriesList.lastElementChild?.querySelector('input[name="exercise"]');
      if (lastInput) lastInput.focus();
    };

    document.getElementById("add-strength")?.addEventListener("click", () => addRow("tpl-strength"));
    document.getElementById("add-cardio")?.addEventListener("click", () => addRow("tpl-cardio"));

    entriesList.addEventListener("click", (e) => {
      const btn = e.target.closest(".remove-row");
      if (!btn) return;
      if (entriesList.children.length <= 1) {
        btn.closest(".entry-row")?.querySelectorAll('input:not([type="hidden"])').forEach((inp) => {
          inp.value = "";
        });
        return;
      }
      btn.closest(".entry-row")?.remove();
    });
  }
})();
