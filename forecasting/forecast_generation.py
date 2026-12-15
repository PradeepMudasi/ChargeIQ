"""Next-day forecasts from the end of the observed historical series."""

from baselines import BASELINES, baseline_predictions
from model_training import fit_model, predict, save_and_verify


def historical_cutoff(history, dates, selected, configurations, model_path):
    results = []
    for target, model in selected.items():
        baseline, = baseline_predictions(dates, target).collect()
        origin, = dates.select("forecast_origin").collect()
        if model in BASELINES:
            value = baseline[model]
            details = {}
        else:
            fitted, training_seconds = fit_model(history, target, model, configurations[target, model],
                                                 baseline.target_date)
            values, prediction_seconds = predict(fitted, dates)
            value = values[baseline.target_date]
            path = model_path(target, model)
            details = {"training_seconds": training_seconds, "prediction_seconds": prediction_seconds,
                       "model_path": path, "reload": save_and_verify(fitted, path, dates, values)}
        results.append({"target_date": baseline.target_date, "forecast_origin": origin.forecast_origin,
                        "prediction_target": target, "model": model, "predicted_value": value, **details})
    return results
