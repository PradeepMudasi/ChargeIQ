"""Start the API with access logging disabled to protect request inputs."""

import argparse

import uvicorn


def main():
    parser = argparse.ArgumentParser(description="Run the ChargeIQ API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run("backend.app:app", host=args.host, port=args.port, access_log=False, timeout_keep_alive=5,
                proxy_headers=False)


if __name__ == "__main__":
    main()

