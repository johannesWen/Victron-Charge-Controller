# EPEX price formulas

Enter an import and an export formula during setup, in **Configure**, or on the card under **Settings → Price formulas**. These all edit the same two tariffs. Enter `25` for a fixed rate of 25 ct/kWh, or leave a field empty to use its sensor price. Saving a formula updates the effective price and recalculates the schedule in Auto mode.

The variable `price` is that direction’s sensor value in **ct/kWh**, including when the sensor reports EUR/kWh. The result is also in ct/kWh. Use numbers with a decimal point, parentheses, and the arithmetic operators `+`, `-`, `*`, and `/`. Multiplication and division take precedence over addition and subtraction. The maximum length is 128 characters.

For example, suppose your import contract adds an energy tax of 10 ct/kWh and a supplier fee of 2 ct/kWh before applying 21% VAT. Set the import formula to `(price + 10 + 2) * 1.21`. For export at the raw market price, use the same market sensor and leave the export formula empty. A market price of 8 ct/kWh then gives **24.20 ct/kWh for import** and **8.00 ct/kWh for export**. Substitute your own contract rates. If a second EPEX sensor already calculates your sell-back rate, select it as the export sensor and leave its formula empty.

Charging uses the import forecast. Discharging uses the export forecast, and feed-in control uses the current export price. A constant gives a current tariff even during a sensor outage. Formulas that use `price` need a valid reading and can be unavailable, for example when dividing by a zero market price. Auto schedules only published price intervals. Zero and negative prices are valid.

**Upgrading from fixed History prices.** Each existing import or export formula takes precedence. If a direction’s formula was blank, its old fixed Buy or Sell price becomes the formula for that direction. That fixed rate now also drives battery control. For example, a migrated Buy price of `25` makes all published import intervals cost 25 ct/kWh to Auto. Existing Buy and Sell text entity IDs continue to work for automations.

These tariffs are also used for [cost and energy tracking](cost-and-energy-tracking.md).
