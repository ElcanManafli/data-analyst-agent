# Dynamic Analysis Skill

Bu skill yalnız standart BI iş axını tamamlandıqdan və ya istifadəçi xüsusi, əvvəlcədən hazırlanmamış bir təhlil/qrafik istədikdə istifadə olunur.

## Nə vaxt istifadə olunur

- Valyuta çevrilməsi, xüsusi dəyər çevirmələri və ya biznes qaydaları (məsələn `USD=1.70`, `EUR=1.85`, `AZN=1.0`).
- Standart KPI siyahısında olmayan custom aggregations, bucket-lər, faizlər və ya sıralamalar.
- Xüsusi Plotly qrafiki, KPI card məlumatı və ya slicer üçün hazır kiçik cədvəl.
- İstifadəçi “bunu belə hesabla”, “şu qayda ilə çevir”, “buna görə qrafik çiz” dedikdə.

## Necə işləyir

1. Əvvəlcə `run_python_analysis(file_path="outputs/cleaned_data.csv", python_code=...)` alətini çağır.
2. Kod yalnız `df`, `pd`, `np`, `px`, `go` ilə işləyir. `df` təmizlənmiş datasetdir.
3. Kodda `result_summary`, `result_df` və ya `result_fig` dəyişənlərini təyin et:
   - `result_summary`: dict və ya str; qısa izahat və əsas rəqəmlər.
   - `result_df`: DataFrame; slicer və cədvəl üçün kiçik, oxunaqlı nəticə.
   - `result_fig`: Plotly figure; `outputs/custom_chart.json` faylına avtomatik yazılır.
4. Alət `status="error"` və dəqiq traceback qaytararsa, kodu oxu, səhvi düzəlt və ən çox bir dəfə yenidən cəhd et. `timeout` xətası qaytararsa kodu sadələşdir və ağır dövr/xarici çağırışları çıxar.
5. Kodun icra müddəti 15 saniyə ilə məhduddur; sandbox bu müddətdə bitməyən prosesi avtomatik dayandırır.
6. Cavabı yalnız alətin qaytardığı rəqəmlərlə, Azərbaycan dilində və qısa şəkildə ver.

## Valyuta çevrilməsi nümunəsi

```python
rates = {"USD": 1.70, "EUR": 1.85, "AZN": 1.0}
cur_col = next(c for c in df.columns if c.lower() == "currency")
price_col = next(c for c in df.columns if "price" in c.lower())
product_col = next(c for c in df.columns if "product" in c.lower())

work = df.copy()
work["unit_price_azn"] = pd.to_numeric(work[price_col], errors="coerce") * work[cur_col].map(rates)
result_df = (
    work.groupby(product_col, dropna=False)["unit_price_azn"]
    .mean()
    .round(2)
    .reset_index(name="ortalama_azn")
    .sort_values("ortalama_azn", ascending=False)
)
result_summary = {
    "qayda": rates,
    "ortalamalar": result_df.head(10).to_dict(orient="records"),
}
result_fig = px.bar(result_df.head(10), x=product_col, y="ortalama_azn", title="Məhsul üzrə ortalama AZN qiymət")
```

## Fərziyyə şəffaflığı

- Cavabın ən sonunda `Fərziyyələr:` başlığı ilə istifadə etdiyin bütün məzənnə, çevirmə və biznes qaydalarını açıqça yaz.
- Nümunə: `Fərziyyələr: 1 USD = 1.70 AZN, 1 EUR = 1.85 AZN, 1 AZN = 1.0 AZN. İstəsəniz fərqli məzənnə ilə yenidən hesablaya bilərəm.`
- Heç bir fərziyyə istifadə etməmisənsə `Fərziyyələr: yoxdur. İstəsəniz fərqli qayda ilə yenidən hesablaya bilərəm.` yaz.
- Fərziyyələri cavabın ortasında gizlətmə; həmişə son bənddə göstər.

## Qaydalar

- Sətir silmə, ilkin dəyərlərin üzərinə yazma və ya məlumat uydurma qadağandır.
- `import`, `open`, `os`, `sys`, `subprocess`, `eval`, `exec`, `__import__`, fayl yazma və oxuma əmrləri sandbox tərəfindən bloklanır.
- Sütun adlarını ehtiyatla tap; mövcud olmayan sütunu uydurma.
- `result_df` üçün 100 sətirdən az, slicer üçün uyğun kateqoriya sütunu saxla.
- Nəticədə real rəqəmlər, istifadə olunan qayda və lazım gəldikdə qısaldılmış nəticə sayı göstərilir.
