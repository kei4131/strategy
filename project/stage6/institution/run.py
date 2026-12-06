"""Run fourteen bounded artificial scenarios without reading personal records."""
import argparse
import csv
import json
from pathlib import Path
import unittest

from funds import Ledger, distribution, emergency, release_review


def scenarios():
    rows = []

    def record(number, title, inputs, expected, actual, basis, status='verified'):
        rows.append(dict(id=number, scenario=title, inputs=inputs, expected=expected, actual=actual,
                         matches=expected == actual, status=status, basis=basis))

    for number, title, values, expected in [
        (1, '收入足够保障后有余量', [15000, 6000, 4000, 10000, 10000], [4000, 6000, 0, 5000]),
        (2, '收入不足生活缺口', [2000, 6000, 4000, 10000, 10000], [2000, 0, 0, 0]),
        (3, '生活已足储备未足', [5000, 10000, 4000, 10000, 10000], [0, 5000, 0, 0]),
        (4, '目标均已满足', [3000, 10000, 10000, 10000, 10000], [0, 0, 0, 3000]),
        (7, '已规划非必要消费在必要储备之后', [5000, 9000, 10000, 10000, 10000, 2000], [1000, 0, 2000, 2000]),
    ]:
        actual = distribution(*values)
        assert sum(actual.values()) == values[0]
        record(number, title, values, expected, list(actual.values()), '审查修正：基本生活、必要储备、计划消费、投资；目标为人工输入，输出只是分配建议')

    for number, title, values, expected in [
        (15, '储备缺口占用全部余款，计划消费暂不获分配',
         [5000, 9000, 4000, 10000, 10000, 2000], [1000, 4000, 0, 0]),
        (16, '储备补足后才分配计划消费',
         [9000, 9000, 4000, 10000, 10000, 2000], [1000, 6000, 2000, 0]),
    ]:
        actual = distribution(*values)
        assert sum(actual.values()) == values[0]
        record(number, title, values, expected, list(actual.values()),
               '人工边界：必要储备优先；计划消费是预算项目，不是新增资金池')

    record(5, '生活周期末余量', [12000, 10000],
           {'status': 'pending_decision', 'reviewable_surplus': 2000, 'executed': 0},
           release_review(12000, 10000), '允许评估释放，释放数额与目的地未定', 'pending_decision')
    changed = {'increased_target': list(distribution(1000, 10000, 6000, 10000, 9000).values()),
               'decreased_target': release_review(6000, 4000)}
    record(6, '专项需求增加或减少', {'reserve': 6000, 'old_target': 6000, 'new_targets': [9000, 4000]},
           {'increased_target': [0, 1000, 0, 0], 'decreased_target': {
               'status': 'pending_decision', 'reviewable_surplus': 2000, 'executed': 0}}, changed,
           '专项与应急内部顺序未定，外层只检查给定合计目标', 'pending_decision')
    record(8, '必要支出超过可用储备', [20000, 5000, 5000, 15000],
           {'status': 'pending_execution_details', 'gap': 10000, 'investment_shortfall': 0, 'executed': 0},
           emergency(20000, 5000, 5000, 15000, assessed=True),
           '6.2.3 允许评估投资提款；提款资产与结算仍待定，紧急不强制等AI', 'pending_decision')

    book = Ledger({'A': 10000}, {('A', 'living'): 10000})
    for i in range(3):
        book.post(str(i), 'spend', 2000, account='A', pool='living')
    proposal = distribution(0, book.total('living'), 0, 10000, 6000)
    record(9, '三周期无收入', {'living': 10000, 'cycles': 3, 'expense_per_cycle': 2000, 'income': 0},
           [4000, 0], [book.total('living'), sum(proposal.values())],
           '保持真实缺口，不自动出售或虚构收入；下一周期保障需人工审查', 'pending_decision')
    book = Ledger({'A': 10000, 'B': 0}, {('A', 'living'): 6000, ('A', 'reserve'): 4000})
    record(10, '物理账户混存', {'account_A': 10000, 'living': 6000, 'reserve': 4000},
           [10000, 6000, 4000], [sum(book.accounts.values()), book.total('living'), book.total('reserve')],
           '6.2.1 同一笔资产只在所属账户下切分')
    book.post('move', 'account_transfer', 1000, account='A', pool='reserve', destination='B')
    book.post('income', 'income', 2000, account='A', pool='living')
    record(11, '内部划转与外部流入', {'internal': 1000, 'external': 2000},
           [12000, 4000, 8000], [sum(book.accounts.values()), book.total('reserve'), book.total('living')],
           '物理划转不增总资产，外部入金独立事件')
    book = Ledger({'A': 10000}, {('A', 'reserve'): 4000, ('A', 'investment'): 6000})
    book.post('r', 'reserve_return', 100, account='A', pool='reserve')
    book.post('i', 'investment_return', 200, account='A', pool='investment')
    record(12, '储备与投资收益归属', {'reserve_return': 100, 'investment_return': 200},
           [4100, 6200, 6000, 100, 200], [book.total('reserve'), book.total('investment'),
           book.capital, book.earnings['reserve'], book.earnings['investment']],
           '收益留在所属池；未模拟资产出售、估值或费用')
    book.post('withdraw_after_confirmed', 'pool_transfer', 2000, account='A', pool='investment', destination='living')
    record(13, '已确认提款后的归属与本金记账', {'transfer_to_living': 2000, 'cash_already_available': True},
           [4000, 4200, 2000, 10300], [book.capital, book.total('investment'), book.total('living'), sum(book.accounts.values())],
           '仅验证已确认且可用现金的内部调拨，投资净转入减少，整体资产不减；卖出与提款审批未实现')
    before = sum(book.accounts.values())
    rejected = False
    try:
        book.post('withdraw_after_confirmed', 'income', 2000, account='A', pool='living')
    except ValueError:
        rejected = True
    record(14, '重复事件及归属重复', {'replayed_event_id': 'withdraw_after_confirmed'},
           [True, before], [rejected, sum(book.accounts.values())], '重复事件拒绝且不改变状态，归属双计由构造测试另验')
    return sorted(rows, key=lambda row: row['id'])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True, type=Path)
    out = parser.parse_args().out
    if out.exists() and any(out.iterdir()):
        parser.error('Use an empty output directory')
    out.mkdir(parents=True, exist_ok=True)
    with (out/'test_results.txt').open('w', encoding='utf-8') as log:
        result = unittest.TextTestRunner(stream=log, verbosity=2).run(
            unittest.defaultTestLoader.discover(str(Path(__file__).parent), pattern='test_funds.py'))
    if not result.wasSuccessful():
        raise SystemExit('Tests failed. Results preserved.')
    rows = scenarios()
    with (out/'scenarios.csv').open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
                             for key, value in row.items()})
    (out/'run.log').write_text(f'Artificial integer cents. {result.testsRun} tests passed; '
                              f'{len(rows)} scenarios; matches={sum(x["matches"] for x in rows)}. '
                              'Pending decisions remain pending. No private ledger input.\n', encoding='utf-8')
    if not all(row['matches'] for row in rows):
        raise SystemExit('Scenario mismatch')


if __name__ == '__main__':
    main()
