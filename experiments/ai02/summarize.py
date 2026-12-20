"""Russian tables built from measured counters, including paired comparisons."""
from pathlib import Path

from common import read, v1

NAMES = {"rules":"Правила ai01","numeric":"Числовой контроль",
         "dolphin":"Dolphin","hybrid":"Гибрид"}
LABELS = ["Продукт","Остаток","Ставка","Бонус","Срок","Лимит","Новый клиент",
          "Подписка","Запрет пополнения","Запрет снятия"]
EXTRA = {"all":"Все поля","present":"Указанные условия","missing":"Пропуски",
         "conflict":"Конфликты с точными цитатами","conflict_detection":"Полнота обнаружения конфликтов",
         "conflict_precision":"Точность меток конфликта","documents":"Документы целиком",
         "clean_documents":"Документы без потерь PDF целиком",
         "clean_fields":"Поля в документах без потерь PDF",
         "pdf_affected_fields":"Поля с потерей строки PDF",
         "evidence_precision":"Точность свидетельств","evidence_recall":"Полнота свидетельств"}


def ratio(pair):
    a,b = pair
    return f"{a}/{b} ({100*a/b:.1f}%)" if b else "нет наблюдений"


def table(out,header,rows):
    out.extend(["| "+" | ".join(header)+" |","|"+"---|"*len(header)])
    out.extend("| "+" | ".join(row)+" |" for row in rows)
    out.append("")


def main():
    data = read("report")
    split = read("split")
    groups = data["groups"]
    methods = list(groups["check"]["methods"])
    out = ["# Результаты на синтетических PDF","",
           "Единица точного совпадения — статус, значения и все первые цитаты с номерами строк. "
           "Числовой контроль добавлен после оценки старых правил. Подробности в [протоколе](README.md).",""]
    for group,title in (("check","Проверка"),("dev","Разработка")):
        info = groups[group]
        scores = info["methods"]
        losses = [d for n,ds in data["pdf_errors"].items() if split[n][0]==group for d in ds]
        out.extend([f"## {title} · {info['documents']} документа","",
                    f"Чтение PDF заняло {info['pdf_ms']:.1f} мс для всех методов совместно. "
                    f"Из {info['rows']} ячеек потеряно {len(losses)}, "
                    f"из них с условиями {sum(bool(r['field']) for r in losses)}.",""])
        labels = {**EXTRA,**dict(zip(v1.FIELDS,LABELS))}
        table(out,["Срез"]+[NAMES[m] for m in methods],[
            [label]+[ratio(scores[m]["counts"][k]) for m in methods] for k,label in labels.items()])
        table(out,["Метод","Python CPU, мс","Сумма времени, мс","Медиана на PDF, мс","Вход / выход, токены"],[
            [NAMES[m],f"{s['python_cpu_ms']:.2f}",f"{s['wall_ms']:.2f}",f"{s['median_ms']:.3f}",
             f"{s['tokens'].get('prompt_tokens',0)} / {s['tokens'].get('completion_tokens',0)}"]
            for m,s in scores.items()])
        if "hybrid" in scores:
            wrong = {m:{(e["id"],e["field"]) for e in s["errors"]} for m,s in scores.items()}
            table(out,["Сравнение с гибридом","Исправлено полей","Потеряно верных","Ошибки обоих"],[
                [NAMES[m],str(len(wrong[m]-wrong["hybrid"])),str(len(wrong["hybrid"]-wrong[m])),
                 str(len(wrong["hybrid"]&wrong[m]))] for m in methods if m!="hybrid"])
    out.extend(["## Указанные условия по семействам",""])
    table(out,["Семейство"]+[NAMES[m] for m in methods],[
        [f]+[ratio(groups[f]["methods"][m]["counts"]["present"]) for m in methods]
        for f in sorted(groups) if f.startswith("F")])
    if "dolphin" in methods:
        run = read("responses")
        out.extend(["## Общий запуск сервера","",
            f"Для {len(run['answers'])} запросов прошло {run['wall_s']:.2f} с, включая запуск и остановку. "
            f"Готовность через {run['startup_s']:.2f} с. CPU дочернего процесса {run['server_cpu_s']:.2f} с. "
            f"Пиковый RSS процесса по macOS {run['server_peak_rss_bytes_macos']/2**20:.1f} МиБ. "
            f"Код завершения после остановки {run['exit_code']}.","",
            "Dolphin и гибрид используют один набор измеренных запросов. Время в таблице — сумма "
            "измерений запросов и отдельной обработки Python, без запуска, чтения PDF и экспорта. "
            "Это не два независимых замера полного цикла. Токены и память сервера не суммируются. "
            "Время Python зависит от текущего прогона. Загрузка GPU, энергия и время редактора не измерялись.",""])
    Path("RESULTS.md").write_text("\n".join(out))


if __name__=="__main__":
    main()
