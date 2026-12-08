"""Response contract for station forms, including ordinary browser submissions."""
from flask import flash, jsonify, redirect, request


def enhanced_form():
    return request.method == "POST" and request.headers.get("Accept") == "application/json"


def saved(destination, message):
    flash(message, "success")
    if enhanced_form():
        return jsonify(location=destination)
    return redirect(destination, 303)


def public_job_failure(reason):
    # Older workers could persist a library exception, including a host path, as the failure reason.
    known_messages = {
        "Model or video integrity check failed.",
        "Unknown demonstration clip.",
        "Inference model unavailable.",
        "Video presentation timestamps are missing or out of order.",
        "No video frames could be decoded.",
        "The private video could not be read.",
        "Interrupted during processing. Review any saved incidents before submitting again.",
    }
    return reason if reason in known_messages else "Processing failed. Check local storage and review any saved incidents."
