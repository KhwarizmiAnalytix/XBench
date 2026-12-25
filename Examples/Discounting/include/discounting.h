// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

#pragma once

#include <vector>

namespace discounting
{
/// exp(-rate * time)
double discount_factor(double rate, double time);

/// The discount factor of each time.
std::vector<double> discount_factors(double rate, const std::vector<double>& times);

/// Value of 1 paid at the end of each of `years` years.
double annuity(double rate, int years);
}  // namespace discounting
