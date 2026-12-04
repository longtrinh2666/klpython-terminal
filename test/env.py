import os
def test():
    print("Hello world")
def clear():
    os.system('cls' if os.name == 'nt' else 'clear')