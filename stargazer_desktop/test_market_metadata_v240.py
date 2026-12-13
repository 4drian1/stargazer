"""Delisted securities leave current retries only after the verified cutoff."""
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
import os

import tdx_supply_v1 as supply


def write_daily(root, code, days):
    path = root/"vipdoc"/"sz"/"lday"/(code+".day")
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(b"".join(pack("<IIIIIfII",d,100,110,90,100,1000.,100,0) for d in days))


class TestDelistedMinuteScope(TestCase):
    def test_retired_symbols_stay_auditable_and_active_symbol_retries(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ,STARGAZER_MARKET_DATA=tmp):
            root=Path(tmp)
            write_daily(root,"sz002731",[20261112])
            write_daily(root,"sz301139",[20261027])
            write_daily(root,"sz000001",[20261119])
            historical={}
            self.assertEqual(supply.codes_needing_minutes(20261119,historical=historical),
                             {"sz000001":[20261119]})
            self.assertEqual(historical["sz002731"]["missing_days"],[20261112])
            self.assertEqual(historical["sz301139"]["missing_days"],[20261027])

    def test_prior_session_and_unexpected_later_trade_remain_in_scope(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ,STARGAZER_MARKET_DATA=tmp):
            root=Path(tmp)
            write_daily(root,"sz002731",[20261112,20261119])
            self.assertEqual(supply.codes_needing_minutes(20261112),{"sz002731":[20261112]})
            self.assertEqual(supply.codes_needing_minutes(20261119),{"sz002731":[20261112,20261119]})


if __name__=="__main__":
    main()
