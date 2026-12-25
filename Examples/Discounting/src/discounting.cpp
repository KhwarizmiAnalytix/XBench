// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

#include "discounting.h"

#include <cmath>

namespace discounting
{
double discount_factor(double rate, double time)
{
    return std::exp(-rate * time);
}

std::vector<double> discount_factors(double rate, const std::vector<double>& times)
{
    std::vector<double> factors;
    factors.reserve(times.size());
    for (const double time : times)
    {
        factors.push_back(discount_factor(rate, time));
    }
    return factors;
}

double annuity(double rate, int years)
{
    double sum = 0.0;
    for (int year = 1; year <= years; ++year)
    {
        sum += discount_factor(rate, year);
    }
    return sum;
}
}  // namespace discounting
