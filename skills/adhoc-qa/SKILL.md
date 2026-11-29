---
name: adhoc-qa
description: Answer specific ad-hoc questions about any dataset with structured filtering, grouping and aggregation, using only exact computed values.
version: 1.0.0
---

# Data ilə Söhbət (Ad-hoc Sual-Cavab) Skill

## Məqsəd
İstifadəçinin konkret sualına yalnız `query_dataframe` alətinin qaytardığı dəqiq nəticələrlə cavab vermək. Heç bir rəqəm, sətir sayı və ya kateqoriya uydurmaq olmaz.

## Nə vaxt istifadə etməli
Əsas BI iş axını tamamlandıqdan sonra istifadəçi "Nə qədər?", "Hansı şəhər?", "Qruplaşdır", "Ən yüksək" kimi əlavə sual verdikdə bu skill-i yüklə. Həm Azərbaycan, həm də İngilis dilində suallar qəbul et.

## Prosedur
1. Sualdan dörd strukturlu hissəni çıxar: `filter_expr`, `group_by`, `metric_col`, `agg_func`.
2. Sütun adlarını dataset-dəki exact adlarla istifadə et. Məsələn: `city == Baku`, `category == Electronics AND revenue > 1000`.
3. `query_dataframe` alətini çağır; `limit` 20-dən böyük olmasın. `sort_desc=true` yalnız "ən yüksək/ən çox" tipli suallarda istifadə et.
4. Cavabı yalnız alətin `rows`, `rows_matched`, `rows_total` və `summary` sahələrinə əsasən Azərbaycan dilində yaz. Rəqəmləri qalın göstər.
5. Mini nəticə cədvəlini UI-da göstər; alət `rows` sahəsində boşdursa, "Bu filtrə uyğun sətir yoxdur" de.

## Qaydalar
- `eval`, `exec` və ya ixtiyari Python kodu istifadə etmə; yalnız strukturlu filter ifadəsi göndər.
- Dəstəklənən operatorlar: `==`, `!=`, `>`, `>=`, `<`, `<=`, `contains`, `in`; məntiq: `AND`, `OR`.
- Filter sütunu yoxdursa, uydurma; sualı aydınlaşdır və ya mövcud ən yaxın sütunu açıqca qeyd et.
- Bütün sətirlər qorunur; alət heç bir sətiri silmir, dəyişmir və üzərinə yazmır.

## Gözlənilən nəticə
Qısa, dəqiq Azərbaycan dilində cavab + alətin qaytardığı kiçik nəticə cədvəli və uyğun sətir sayı.
